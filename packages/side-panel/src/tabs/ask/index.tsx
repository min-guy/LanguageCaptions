import type { Lang } from "@lla/shared-types";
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
  const lang = (ctx.track?.lang && ctx.track.lang !== "und" ? ctx.track.lang : ctx.helpLang) as Lang;

  const ask = async () => {
    const q = question.trim();
    if (!q || !cue) return;
    abort.current?.abort();
    const ac = new AbortController();
    abort.current = ac;
    setQuestion("");
    const turn: Turn = { q, a: "", status: "loading", cueText: cue.text };
    setTurns((t) => [...t, turn]);
    const update = (patch: Partial<Turn>) => setTurns((t) => t.map((x) => (x === turn ? Object.assign(turn, patch) && { ...turn } : x)));
    try {
      let a = "";
      for await (const piece of ctx.engine.explain({ lang, cueText: cue.text, helpLang: ctx.helpLang, mode: "ask", question: q, sessionId: ctx.session.sessionId }, ac.signal)) {
        a += piece;
        if (!ac.signal.aborted) update({ a });
      }
      update({ status: "ok" });
    } catch (e) {
      if (!ac.signal.aborted) update({ status: "error", a: (e as Error)?.message ?? String(e) });
    }
  };

  return (
    <div className="lla-ask" data-testid="tab-ask">
      <div className="lla-ask-line">{cue ? cue.text : <span className="lla-dim">No current line</span>}</div>
      <div className="lla-ask-turns">
        {turns.map((t, i) => (
          <div key={i} className={`lla-ask-turn ${t.status}`}>
            <div className="lla-ask-q"><span className="lla-dim">{t.cueText}</span><br />{t.q}</div>
            <div className="lla-ask-a" aria-live="polite">{t.a || (t.status === "loading" ? "…" : "")}</div>
          </div>
        ))}
      </div>
      <form onSubmit={(e) => { e.preventDefault(); void ask(); }}>
        <input aria-label="Question" placeholder="Ask about this line…" value={question} disabled={!cue}
          onKeyDown={(e) => e.stopPropagation()} onChange={(e) => setQuestion(e.target.value)} />
        <button type="submit" disabled={!cue || !question.trim()}>Ask</button>
      </form>
    </div>
  );
}

const tab: TabDefinition = {
  id: "ask",
  label: "Ask",
  order: 3,
  component: AskTab,
};
export default tab;
