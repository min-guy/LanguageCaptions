import type http from "node:http";
import type { WsServerEvent } from "@lla/shared-types";
import { WebSocket, WebSocketServer } from "ws";
import { validate } from "./schemas.js";
import type { MockState } from "./state.js";

interface Client { ws: WebSocket; sessionId?: string; pending?: { type: "audio.pcm" | "ocr.frame" | "ingest.segment"; payload: any }; rawSeq: number }

const SCHEMA_BY_TYPE: Record<string, string> = {
  "session.playback": "WsSessionPlayback", "session.attach": "WsSessionAttach", "audio.pcm": "WsAudioPcm", "ocr.frame": "WsOcrFrame", "ingest.segment": "WsIngestSegment",
};

export function attachWebSocket(server: http.Server, state: MockState, o: { path: string; tokenOk: (req: http.IncomingMessage) => boolean }) {
  const wss = new WebSocketServer({ noServer: true, handleProtocols: (protocols) => [...protocols].find((p) => p.startsWith("bearer.")) ?? false });
  const clients = new Set<Client>();

  server.on("upgrade", (req, socket, head) => {
    const path = new URL(req.url ?? "/", "http://x").pathname;
    if (path !== o.path) { socket.write("HTTP/1.1 404 Not Found\r\nConnection: close\r\n\r\n"); return void socket.destroy(); }
    if (!o.tokenOk(req)) { socket.write("HTTP/1.1 401 Unauthorized\r\nConnection: close\r\n\r\n"); return void socket.destroy(); }
    wss.handleUpgrade(req, socket, head, (ws) => wss.emit("connection", ws, req));
  });

  const send = (c: Client, ev: WsServerEvent) => { if (c.ws.readyState === WebSocket.OPEN) c.ws.send(JSON.stringify(ev)); };
  const broadcast = (ev: WsServerEvent, sessionId?: string) => {
    for (const c of clients) if (!sessionId || c.sessionId === sessionId) send(c, ev);
  };

  /** Acknowledge a streamed chunk. The contract has no ack event, so every 5th chunk yields a live cueUpdate. */
  function liveCue(c: Client, kind: "asr" | "ocr", seq: number, timestampMs: number) {
    if (!c.sessionId || seq % 5 !== 0) return;
    send(c, { type: "session.cueUpdate", payload: { sessionId: c.sessionId, trackId: `${c.sessionId}-${kind}`, live: true, cues: [{ id: `live-${kind}-${seq}`, startMs: Math.max(0, timestampMs), endMs: Math.max(0, timestampMs) + 1500, text: `[mock ${kind.toUpperCase()}] chunk ${seq}` }] } });
  }

  function complete(c: Client, type: "audio.pcm" | "ocr.frame" | "ingest.segment", p: any, bytes: number) {
    if (type === "audio.pcm") { state.traffic.pcmChunks++; state.traffic.pcmBytes += bytes; liveCue(c, "asr", p.seq, p.timestampMs); }
    else if (type === "ocr.frame") { state.traffic.ocrFrames++; state.traffic.ocrBytes += bytes; liveCue(c, "ocr", p.seq, p.timestampMs); }
    else {
      state.traffic.ingestSegments++; state.traffic.ingestBytes += bytes;
      const job = state.jobs.find((j) => j.id === p.jobId);
      if (!job) return;
      if (p.last) state.finishJob(job);
      else { job.status = "running"; job.progress = Math.min(0.9, Math.round((job.progress + 0.1) * 100) / 100); job.updatedAt = new Date().toISOString(); state.emit({ type: "job.progress", payload: structuredClone(job) }); }
    }
  }

  function onJson(c: Client, text: string) {
    let ev: any;
    try { ev = JSON.parse(text); } catch { return void console.warn("[mock-engine] ws: ignoring non-JSON text frame"); }
    const schema = SCHEMA_BY_TYPE[ev?.type];
    if (!schema) return void console.warn(`[mock-engine] ws: ignoring unknown event type ${String(ev?.type)}`);
    const v = validate(schema, ev);
    if (!v.ok) return void console.warn(`[mock-engine] ws: invalid ${ev.type}: ${v.errors.join("; ")}`);
    const p = ev.payload;
    switch (ev.type) {
      case "session.playback": {
        state.traffic.playbackEvents++;
        const s = state.sessions.get(p.sessionId);
        if (s) { s.timeMs = p.timeMs; s.rate = p.rate; s.paused = p.paused; }
        break;
      }
      case "session.attach": {
        c.sessionId = p.sessionId;
        let s = state.sessions.get(p.sessionId);
        if (!s) { s = { id: p.sessionId, mediaId: "", helpLang: "en", timeMs: 0, rate: 1, paused: true, extraTracks: [] }; state.sessions.set(s.id, s); }
        const tracks = state.tracksFor(s);
        send(c, { type: "session.tracks", payload: { sessionId: s.id, tracks } });
        // Simulate a late translation arriving after the first payload (MT finishing).
        const first = tracks[0]?.cues?.[0];
        if (first) setTimeout(() => send(c, { type: "session.cueUpdate", payload: { sessionId: s!.id, trackId: tracks[0]!.id, live: false, cues: [first] } }), 150);
        break;
      }
      case "audio.pcm": case "ocr.frame": case "ingest.segment": {
        c.sessionId ??= p.sessionId;
        if (p.dataBase64 !== undefined) complete(c, ev.type, p, Buffer.from(p.dataBase64, "base64").length);
        else if ((p.byteLength ?? 0) === 0) complete(c, ev.type, p, 0);
        else c.pending = { type: ev.type, payload: p }; // bytes follow as a binary frame
        break;
      }
    }
  }

  wss.on("connection", (ws) => {
    const c: Client = { ws, rawSeq: 0 };
    clients.add(c);
    ws.on("message", (data, isBinary) => {
      if (!isBinary) return onJson(c, data.toString("utf8"));
      const bytes = (data as Buffer).length;
      if (c.pending) { const { type, payload } = c.pending; c.pending = undefined; complete(c, type, payload, bytes); }
      else complete(c, "audio.pcm", { seq: c.rawSeq++, timestampMs: 0 }, bytes); // bare binary frame = raw PCM for the attached session
    });
    ws.on("close", () => clients.delete(c));
    ws.on("error", () => clients.delete(c));
  });

  return {
    broadcast,
    close() { for (const c of clients) c.ws.terminate(); clients.clear(); wss.close(); },
  };
}
