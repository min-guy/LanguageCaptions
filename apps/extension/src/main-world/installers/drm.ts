import type { Post } from "../index.js";

/** 6J: report EME (DRM) use so "Save for offline" is disabled on protected pages. Keeps the original behaviour. */
export default function install(post: Post): void {
  const nav = navigator as Navigator & { requestMediaKeySystemAccess?: (...a: unknown[]) => Promise<unknown> };
  const orig = nav.requestMediaKeySystemAccess;
  if (typeof orig !== "function") return;
  const patched = function requestMediaKeySystemAccess(this: unknown, ...a: unknown[]) {
    const ks = String(a[0] ?? "");
    if (!/clearkey/i.test(ks)) post("page.drm", { keySystem: ks });
    return orig.apply(this ?? nav, a);
  };
  try {
    Object.defineProperty(patched, "name", { value: orig.name });
    const str = Function.prototype.toString.call(orig);
    Object.defineProperty(patched, "toString", { value: () => str, configurable: true, writable: true });
    Object.defineProperty(Navigator.prototype, "requestMediaKeySystemAccess", { value: patched, configurable: true, writable: true });
  } catch { /* leave as is */ }
}
