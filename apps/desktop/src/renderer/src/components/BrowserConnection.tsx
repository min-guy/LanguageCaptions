/** Connect the browser extension: register the native host (automatic pairing), or pair by hand with the engine's code. */
import { useCallback, useEffect, useState } from "react";
import { EXTENSION_ID, type BrowserLinkStatus } from "../../../shared/ipc";
import { useEngine } from "../lib/engine";

const BROWSER_LABEL: Record<string, string> = { brave: "Brave", chromium: "Chromium", chrome: "Google Chrome", edge: "Microsoft Edge" };
const PLACEHOLDER = "a".repeat(32);

function Copy({ text, label }: { text: string; label: string }) {
  const [done, setDone] = useState(false);
  return <button type="button" aria-label={label} onClick={() => void navigator.clipboard?.writeText(text).then(() => { setDone(true); setTimeout(() => setDone(false), 1500); })}>{done ? "Copied" : "Copy"}</button>;
}

export function BrowserConnection() {
  const { bridge, info } = useEngine();
  const [st, setSt] = useState<BrowserLinkStatus>();
  const [id, setId] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string }>();

  const refresh = useCallback(() => { void bridge?.getBrowserLink?.().then(setSt).catch(() => undefined); }, [bridge]);
  useEffect(refresh, [refresh, info.status, info.baseUrl]);

  if (!bridge?.getBrowserLink) return <p>Install the browser extension, then connect it from Settings → Browser in the desktop app.</p>;

  const cleanId = id.trim().toLowerCase();
  const validId = /^[a-p]{32}$/.test(cleanId);
  const setUp = (st?.hosts ?? []).filter((h) => h.extensionIds.some((x) => x !== PLACEHOLDER));
  const install = async () => {
    setBusy(true); setMsg(undefined);
    try {
      setSt(await bridge.installBrowserLink(cleanId));
      setMsg({ ok: true, text: "Done. In the extension, click “Retry connection” (or reload it): it connects by itself from now on." });
      setId("");
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message.replace(/^Error invoking remote method '[^']+': (Error: )?/, "") });
    } finally { setBusy(false); }
  };

  return (
    <div className="browser-connection">
      <h3>Automatic connection (recommended)</h3>
      {!st ? <p>Checking…</p> : !st.available ? <p>{st.reason}</p> : (
        <>
          {setUp.length ? (
            <ul aria-label="Browsers set up">
              {setUp.map((h) => (
                <li key={h.manifest}>{BROWSER_LABEL[h.browser] ?? h.browser}{h.profile ? <> (profile <code>{h.profile}</code>)</> : null}: set up for extension {h.extensionIds.filter((x) => x !== PLACEHOLDER).map((x) => <code key={x}>{x}</code>)}
                  {!h.launcherExists && <span className="error"> (its helper is missing: set it up again below)</span>}</li>
              ))}
            </ul>
          ) : <p>Not set up yet: it is set up by itself while the engine runs (press Refresh).</p>}
          <ol>
            <li>Install the extension: on your browser's extensions page (for example <code>brave://extensions</code>) turn on <b>Developer mode</b>, choose <b>Load unpacked</b> and pick <code>apps/extension/dist/chrome-mv3</code>.</li>
            <li>That's all: this app sets up the connection by itself for every Chromium-based browser on this computer (Brave, Chromium, Chrome, Edge), and the extension pairs on its own, also after restarts. Its ID is always <code data-testid="extension-id">{EXTENSION_ID}</code>.</li>
          </ol>
          <details>
            <summary>A copy of the extension with another ID</summary>
            <form onSubmit={(e) => { e.preventDefault(); if (validId) void install(); }}>
              <label>Extension ID <input value={id} onChange={(e) => setId(e.target.value)} placeholder="abcdefghijklmnopabcdefghijklmnop" spellCheck={false} size={36} aria-label="Extension ID" /></label>{" "}
              <button type="submit" disabled={!validId || busy}>{busy ? "Setting up…" : "Set up"}</button>
            </form>
            <button type="button" disabled={busy} onClick={() => { setId(EXTENSION_ID); }}>Use the usual ID</button>
          </details>
          {id && !validId && <p className="hint">An extension ID is 32 letters from a to p.</p>}
        </>
      )}
      {msg && <p role={msg.ok ? "status" : "alert"} className={msg.ok ? "" : "error"}>{msg.text}</p>}

      <h3>Or pair by hand</h3>
      <p>In the extension's Engine connection page (its popup or Options), put this address under “Engine URL override” and press “Use this URL”, then type the code and press Pair.</p>
      <dl>
        <dt>Engine address</dt>
        <dd>{st?.engineUrl ? <><code data-testid="engine-url">{st.engineUrl}</code> <Copy text={st.engineUrl} label="Copy engine address" /></> : "the engine is not running"}</dd>
        <dt>Pairing code</dt>
        <dd>{st?.pairingCode ? <><code data-testid="pairing-code" className="pairing-code">{st.pairingCode}</code> <Copy text={st.pairingCode} label="Copy pairing code" /></> : "not available"}</dd>
      </dl>
      <p className="hint">The code works once and changes after every pairing. The address stays the same after restarts (port 41923) unless another program has that port; the automatic connection follows it either way.</p>
      <button type="button" onClick={refresh}>Refresh</button>
    </div>
  );
}
