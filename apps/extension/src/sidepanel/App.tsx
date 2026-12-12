import { useEffect, useMemo, useState } from "react";
import { EngineClient, SessionView } from "@lla/engine-client";
import { SidePanel } from "@lla/side-panel";
import type { PlayerControls } from "@lla/adapters-core";
import { request, watchStatus } from "../ui/bg.js";
import type { EngineStatus } from "../shared/protocol.js";
import { PairingUi } from "../ui/PairingUi.js";

/**
 * Side panel host (5D owns src/sidepanel from here on). Opens a fixture session (first library item) on the
 * paired engine and renders <SidePanel/>. TODO(5B/5D): bind to the active tab's real session and route
 * `controls` through the background router to the player frame (no-op here).
 */
const noopControls: PlayerControls = { seek() {}, play() {}, pause() {}, setRate() {} };

export function App() {
  const [status, setStatus] = useState<EngineStatus>({ state: "unconfigured" });
  const [live, setLive] = useState<{ client: EngineClient; view: SessionView } | null>(null);
  const [error, setError] = useState("");

  useEffect(() => watchStatus(setStatus), []);

  useEffect(() => {
    if (status.state !== "open") return;
    let view: SessionView | null = null;
    let client: EngineClient | null = null;
    let off = false;
    void (async () => {
      try {
        const cfg = await request<{ baseUrl: string; token?: string } | null>("engine.getConfig");
        if (!cfg?.token) return;
        client = new EngineClient({ baseUrl: cfg.baseUrl, token: cfg.token, keepaliveMs: 20_000 });
        const first = (await client.listMedia()).items[0];
        if (!first) return setError("Engine library is empty");
        const { sessionId } = await client.createSession({ media: first.media });
        if (off) return;
        view = new SessionView(client, sessionId, { host: "chrome", clientKind: "extension" });
        setLive({ client, view });
      } catch (e) { setError((e as Error).message); }
    })();
    return () => { off = true; setLive(null); view?.dispose(); client?.close(); };
  }, [status.state]);

  const controls = useMemo(() => noopControls, []);
  if (status.state !== "open") return <PairingUi compact />;
  if (!live) return <p style={{ padding: 12 }}>{error || "Opening session..."}</p>;
  return <SidePanel session={live.view} engine={live.client} host="chrome" controls={controls} />;
}
