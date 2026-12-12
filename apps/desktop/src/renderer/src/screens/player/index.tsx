export const route = { label: "Player", order: 2 };

/** Placeholder: 3A fills the video area and embeds the SidePanel in the slot. */
export default function Player() {
  return (
    <div className="player">
      <div className="video"><video data-testid="player-video" controls /></div>
      <aside data-testid="panel-slot" className="panel-slot">Side panel slot</aside>
    </div>
  );
}
