import { installCaptureHook } from "@lla/adapters-capture";
import type { Post } from "../index.js";

/** 5A: fetch/XHR subtitle + manifest capture in every frame. */
export default function install(post: Post): void {
  installCaptureHook(window, post as never);
}
