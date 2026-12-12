import { installYouTube } from "@lla/adapter-youtube";
import type { Post } from "../index.js";

/** 5C: YouTube player response (caption list) + on-demand caption loading; no-op on other sites. */
export default function install(post: Post): void {
  if (window === window.top) installYouTube(window, post);
}
