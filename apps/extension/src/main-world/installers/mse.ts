import { createRecorder } from "../../download/capture.js";
import type { Post } from "../index.js";

/** Save from the player: copy what the page's player appends to its MediaSource (see download/capture.ts). */
export default function install(_post: Post): void {
  createRecorder(window);
}
