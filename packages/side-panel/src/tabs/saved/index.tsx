/** Saved tab: lines mined from this media item. */
import type { PanelContext, TabDefinition } from "../../types.js";

function SavedTab(_props: { ctx: PanelContext }) {
  return (
    <div className="lla-empty" data-testid="tab-saved-shell">
      <p>Saved</p>
      <p className="lla-dim">Coming soon.</p>
    </div>
  );
}

const tab: TabDefinition = {
  id: "saved",
  label: "Saved",
  order: 2,
  component: SavedTab,
};
export default tab;
