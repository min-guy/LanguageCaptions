/** Settings → Translation: Gemini (online, own API key) or a local model; both translate line by line with context. */
import { useEffect, useState } from "react";
import { useEngine } from "../../../lib/engine";
import { useSettings } from "../../../lib/settings";

export const section = { id: "translation", label: "Translation", order: 2.5 };

export interface TranslationStatus { provider: string; geminiModel: string; hasGeminiKey: boolean; localContext: boolean; offline: boolean }

export default function Translation() {
  const { client } = useEngine();
  const { settings, user, save } = useSettings();
  const [st, setSt] = useState<TranslationStatus>();
  const [key, setKey] = useState("");
  const [msg, setMsg] = useState<string>();
  const load = () => client?.request<TranslationStatus>("GET", "/translation").then(setSt, (e: Error) => setMsg(e.message));
  useEffect(() => { void load(); }, [client]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!settings || !st) return <p>Loading…</p>;
  const t = user.translation ?? {};
  const provider = t.provider ?? "local";
  const setProvider = async (p: "local" | "gemini") => { await save({}, { translation: { ...t, provider: p } }); void load(); };
  const saveKey = async (k: string) => {
    if (!client) return;
    setSt(await client.request<TranslationStatus>("PUT", "/translation/gemini-key", { body: { key: k } }));
    setKey("");
    setMsg(k ? "Key saved." : "Key removed.");
  };
  const test = async () => {
    if (!client) return;
    setMsg("Testing…");
    const r = await client.request<{ ok: boolean; sample?: string; model?: string; error?: string }>("POST", "/translation/gemini-test");
    const chosen = t.geminiModel ?? st?.geminiModel;
    const via = r.model && r.model !== chosen ? ` (${chosen} was busy, so ${r.model} answered; this happens automatically)` : "";
    setMsg(r.ok ? `Works: "안녕하세요, 만나서 반가워요." → "${r.sample}"${via}` : `Didn't work: ${r.error}`);
  };
  return (
    <section aria-label="Translation">
      <h2>Translation</h2>
      <p className="dim">Machine translations of subtitles are made line by line, with the lines around each one and
        the show's title as context, so every line gets its own translation.</p>
      <label><input type="radio" name="provider" checked={provider === "local"} onChange={() => void setProvider("local")} />{" "}
        <b>On this computer</b> — free, unlimited, works offline</label>
      <label><input type="radio" name="provider" checked={provider === "gemini"} onChange={() => void setProvider("gemini")} />{" "}
        <b>Gemini (online)</b> — best quality; falls back to this computer when offline or over the free limit</label>

      <div className="card-box" style={{ padding: "12px 16px", margin: "12px 0" }}>
        <h3 style={{ marginTop: 0 }}>On this computer</h3>
        {st.localContext
          ? <p data-testid="local-context">Your translation model uses context.</p>
          : <p data-testid="local-context">Your translation model (NLLB) translates sentence by sentence without context.
              For better results pick a <b>Hy-MT2</b> model under Settings → Models → Translation (the 1.8B one fits
              small GPUs; 7B needs about 5 GB of VRAM for full speed and also runs on more modest hardware, slower).</p>}
      </div>

      <div className="card-box" style={{ padding: "12px 16px", margin: "12px 0" }}>
        <h3 style={{ marginTop: 0 }}>Gemini</h3>
        <p className="small">Needs your own free API key from Google AI Studio (aistudio.google.com → Get API key).
          Only the subtitle lines and the show's title are sent to Google; on the free tier Google may use them to
          improve its products. Nothing is sent in Offline mode.</p>
        <div className="row">
          <input type="password" aria-label="Gemini API key" placeholder={st.hasGeminiKey ? "A key is saved (hidden)" : "Paste your API key"}
            value={key} onChange={(e) => setKey(e.target.value)} style={{ flex: 1, minWidth: 220 }} autoComplete="off" />
          <button className="primary" disabled={!key.trim()} onClick={() => void saveKey(key.trim())}>Save key</button>
          {st.hasGeminiKey && <button onClick={() => void test()}>Test</button>}
          {st.hasGeminiKey && <button onClick={() => void saveKey("")}>Remove</button>}
        </div>
        <label>Model{" "}
          <input aria-label="Gemini model" value={t.geminiModel ?? st.geminiModel} style={{ width: 240 }}
            onChange={(e) => void save({}, { translation: { ...t, geminiModel: e.target.value.trim() || undefined } })} />
          <small className="dim"> "gemini-flash-latest" follows Google's current fast model; when the model is busy a
            lighter Gemini model is tried, then this computer's model</small>
        </label>
        {st.offline && <p className="note">Offline mode is on: Gemini is not used.</p>}
      </div>
      {msg && <p role="status">{msg}</p>}
      <p className="small dim">Already translated episodes keep their translation: press "Translate" in the Player to redo one.</p>
    </section>
  );
}
