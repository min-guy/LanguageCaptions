import { useEffect, useRef, useState } from "react";
import type { PanelContext, TabDefinition } from "../../types.js";

interface Turn { q: string; a: string; status: "loading" | "ok" | "error"; cueText: string }

/** 4C: ask the local LLM about the current line; answers stream in. */
function AskTab({ ctx }: { ctx: PanelContext }) {
  const [question, setQuestion] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const abort = useRef<AbortController | null>(null);
  useEffect(() => () => abort.current?.abort(), []);
  const idx = ctx.activeIndex >= 0 ? ctx.activeIndex : ctx.anchorIndex;
  const cue = idx >= 0 ? ctx.cues[idx] : undefined;
  const lang = ctx.textLang;

  const ask = async () => {
    const q = question.trim();
    if (!q) return;
    abort.current?.abort();
    const ac = new AbortController();
    abort.current = ac;
    setQuestion("");
    // each turn gets a fixed slot; updates replace that slot (the old identity check only matched the first update)
    let slot = -1;
    setTurns((t) => { slot = t.length; return [...t, { q, a: "", status: "loading", cueText: cue?.text ?? "" }]; });
    const update = (patch: Partial<Turn>) => setTurns((t) => t.map((x, i) => (i === slot ? { ...x, ...patch } : x)));
    try {
      let a = "";
      for await (const piece of ctx.engine.explain({ lang, cueText: cue?.text ?? "", helpLang: ctx.helpLang, mode: "ask", question: q, sessionId: ctx.session.sessionId }, ac.signal)) {
        a += piece;
        if (!ac.signal.aborted) update({ a });
      }
      update({ status: "ok" });
    } catch (e) {
      if (!ac.signal.aborted) update({ status: "error", a: askError(e) });
    }
  };

  return (
    <div className="lla-ask" data-testid="tab-ask">
      <div className="lla-ask-line">{cue ? cue.text : <span className="lla-dim">No subtitle line yet: ask a general question, or play the video to ask about a line.</span>}</div>
      <div className="lla-ask-turns">
        {turns.map((t, i) => (
          <div key={i} className={`lla-ask-turn ${t.status}`}>
            <div className="lla-ask-q"><span className="lla-dim">{t.cueText}</span><br />{t.q}</div>
            <div className="lla-ask-a" aria-live="polite">{t.a || (t.status === "loading" ? "…" : "")}</div>
          </div>
        ))}
      </div>
      <form onSubmit={(e) => { e.preventDefault(); void ask(); }}>
        <input aria-label="Question" placeholder={cue ? "Ask about this line…" : "Ask a question…"} value={question}
          onKeyDown={(e) => e.stopPropagation()} onChange={(e) => setQuestion(e.target.value)} />
        <button type="submit" disabled={!question.trim()}>Ask</button>
      </form>
    </div>
  );
}

/** Readable reason when the local AI can't answer. */
function askError(e: unknown): string {
  const m = (e as Error)?.message ?? String(e);
  if (/not installed|llama-server/i.test(m)) return "The local AI isn't installed: install llama.cpp (Arch/CachyOS: sudo pacman -S llama-cpp ggml-cuda), then restart the app.";
  if (/model|unavailable|download/i.test(m)) return `The AI model isn't ready: download it in Settings → AI models. (${m})`;
  return m;
}

const tab: TabDefinition = {
  id: "ask",
  label: "Ask",
  order: 3,
  component: AskTab,
};
export default tab;
