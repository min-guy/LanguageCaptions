import type { PanelContext, TabDefinition } from "../../types.js";

function WordsTab(_props: { ctx: PanelContext }) {
  return (
    <div className="lla-empty" data-testid="tab-words-shell">
      <p>Words</p>
      <p className="lla-dim">Coming soon.</p>
    </div>
  );
}

const tab: TabDefinition = {
  id: "words",
  label: "Words",
  order: 1,
  badge: (ctx) => (ctx.stats.unknownLemmas > 0 ? ctx.stats.unknownLemmas : undefined),
  component: WordsTab,
};
export default tab;
