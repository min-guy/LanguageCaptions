import { useEffect, useState } from "react";
import { DEV_ENGINE_URL, type EngineStatus } from "../shared/protocol.js";
import { request, watchStatus } from "./bg.js";

/**
 * Pairing UI shared by the options page and the popup.
 * Normal path: the native host pairs automatically (set up in the desktop app's Settings → Browser with this extension's
 * id, shown here). Fallback: the 6-digit code and engine address shown on that same page.
 * Dev: override the engine URL (mock engine = http://127.0.0.1:47100).
 */
/** This extension's id (what the desktop app's native host registration allows). */
const extensionId: string | undefined = (globalThis as { chrome?: { runtime?: { id?: string } } }).chrome?.runtime?.id;

export function PairingUi({ compact = false }: { compact?: boolean }) {
  const [status, setStatus] = useState<EngineStatus>({ state: "unconfigured" });
  const [code, setCode] = useState("");
  const [url, setUrl] = useState("");
  const [msg, setMsg] = useState<string>("");

  useEffect(() => watchStatus(setStatus), []);
  useEffect(() => { if (status.baseUrl && !url) setUrl(status.baseUrl); }, [status.baseUrl, url]);

  const run = async (type: string, payload: unknown) => {
    setMsg("");
    const r = await request<{ ok?: boolean; error?: string }>(type, payload).catch((e: Error) => ({ ok: false, error: e.message }));
    setMsg(r?.ok === false ? (r.error ?? "failed") : "");
  };

  return (
    <section style={{ fontFamily: "system-ui, sans-serif", minWidth: compact ? 300 : undefined, maxWidth: 480, padding: 12 }}>
      <h2 style={{ marginTop: 0 }}>Engine connection</h2>
      <p data-testid="status">Status: <b>{status.state}</b>{status.via ? ` (via ${status.via})` : ""}{status.baseUrl ? ` - ${status.baseUrl}` : ""}</p>
      {status.error && <p role="alert">{status.error}</p>}
      {status.state !== "open" && (
        <p data-testid="connect-help">
          To connect automatically, paste this extension's ID into the desktop app (Settings → Browser), then press Retry connection:{" "}
          {extensionId ? <code style={{ userSelect: "all" }} data-testid="extension-id">{extensionId}</code> : "(see your browser's extensions page)"}.
          {" "}Or enter the engine address and the 6-digit code shown on that page.
        </p>
      )}
      <form onSubmit={(e) => { e.preventDefault(); void run("engine.pair", { code, ...(url ? { baseUrl: url } : {}) }); }}>
        <label>Pairing code (6 digits){" "}
          <input value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))} inputMode="numeric" maxLength={6} aria-label="Pairing code" />
        </label>{" "}
        <button type="submit" disabled={code.length !== 6}>Pair</button>
      </form>
      <details open={!compact} style={{ marginTop: 12 }}>
        <summary>Engine URL override (development)</summary>
        <input style={{ width: "100%" }} value={url} onChange={(e) => setUrl(e.target.value)} placeholder={DEV_ENGINE_URL} aria-label="Engine URL" />
        <button type="button" onClick={() => void run("engine.setOverride", { baseUrl: url || DEV_ENGINE_URL })}>Use this URL</button>{" "}
        <button type="button" onClick={() => setUrl(DEV_ENGINE_URL)}>Mock engine</button>{" "}
        <button type="button" onClick={() => void run("engine.setOverride", { baseUrl: null })}>Back to auto-discovery</button>
      </details>
      <p><button type="button" onClick={() => void run("engine.retry", undefined)}>Retry connection</button></p>
      {msg && <p role="alert">{msg}</p>}
    </section>
  );
}
