import type { ModeDefinition } from "../../types.js";

/** 7C: listening practice — the line being played is hidden until it ends (click to peek); translation hidden too. */
const mode: ModeDefinition = { id: "listen", label: "Listen", order: 3, hidden: true, listen: true };
export default mode;
