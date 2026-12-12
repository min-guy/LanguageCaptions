/** Toolbar popup entry: open/activate the study panel on the current tab, then engine status and pairing. */
import { useState } from "react";
import { createRoot } from "react-dom/client";
import { request } from "../../ui/bg.js";
import { PairingUi } from "../../ui/PairingUi.js";

function PanelActions() {
  const [msg, setMsg] = useState("");
  const go = async (capture: boolean) => {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab?.id) return;
    // sidePanel.open needs the click's user gesture, so it runs before anything awaited.
    const opened = chrome.sidePanel.open({ tabId: tab.id }).catch((e: Error) => setMsg(e.message));
    if (capture) {
      const r = await request<{ ok?: boolean; active?: boolean; error?: string }>("activate.toggle", { tabId: tab.id }).catch((e: Error) => ({ ok: false, error: e.message }));
      if (r?.ok === false) setMsg(r.error ?? "activation failed");
    }
    await opened;
    if (!capture) window.close();
  };
  return (
    <section style={{ fontFamily: "system-ui, sans-serif", padding: "12px 12px 0" }}>
      <button type="button" onClick={() => void go(false)}>Open study panel</button>{" "}
      <button type="button" onClick={() => void go(true)} title="Also capture tab audio (for sites without subtitles): Alt+L">Start / stop audio capture</button>
      {msg && <p role="alert">{msg}</p>}
    </section>
  );
}

createRoot(document.getElementById("root")!).render(<><PanelActions /><PairingUi compact={true} /></>);
