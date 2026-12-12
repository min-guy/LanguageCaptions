import type { PanelContext, TabDefinition } from "../../types.js";

function AskTab(_props: { ctx: PanelContext }) {
  return (
    <div className="lla-empty" data-testid="tab-ask-shell">
      <p>Ask</p>
      <p className="lla-dim">Coming soon.</p>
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
