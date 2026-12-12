/**
 * 5A: MAIN-world fetch/XHR hook (document_start, every frame). Low detectability: the patched functions keep
 * their names/length and `toString()` output; bodies are read from a clone, only for responses that pass the
 * cheap `maybeInteresting` pre-filter, and are size-limited before being posted.
 */
import { classify, langFromUrl, maybeInteresting } from "./classify.js";

export const MAX_CAPTURE_BYTES = 900_000;

export interface CapturedSubtitle { url: string; format: string; body: string; lang?: string; via: "fetch" | "xhr" | "track" }
export interface CapturedManifest { url: string; manifest: "hls" | "dash"; body: string }

export type CapturePost = (type: "capture.subtitle" | "capture.manifest", payload: CapturedSubtitle | CapturedManifest) => void;

const HOOKED = Symbol.for("lla.capture.hooked");

function disguise<T extends (...a: never[]) => unknown>(patched: T, original: T): T {
  try {
    Object.defineProperty(patched, "name", { value: original.name });
    Object.defineProperty(patched, "length", { value: original.length });
    const str = Function.prototype.toString.call(original);
    Object.defineProperty(patched, "toString", { value: () => str, configurable: true, writable: true });
  } catch { /* non-configurable in some engines */ }
  return patched;
}

export function handleBody(url: string, contentType: string, body: string, via: "fetch" | "xhr", post: CapturePost): void {
  if (!body || body.length > MAX_CAPTURE_BYTES * 4) return;
  const c = classify(url, contentType, body);
  if (c.kind === "subtitle") {
    const lang = langFromUrl(url);
    post("capture.subtitle", { url, format: c.format, body: body.slice(0, MAX_CAPTURE_BYTES), ...(lang ? { lang } : {}), via });
  } else if (c.kind === "manifest") {
    post("capture.manifest", { url, manifest: c.manifest, body: body.slice(0, 200_000) });
  }
}

export function installCaptureHook(win: Window & typeof globalThis, post: CapturePost): void {
  const w = win as unknown as Record<symbol, unknown>;
  if (w[HOOKED]) return;
  w[HOOKED] = true;

  const origFetch = win.fetch;
  if (typeof origFetch === "function") {
    const patched = function fetch(this: unknown, ...args: Parameters<typeof win.fetch>) {
      const p = origFetch.apply(this ?? win, args);
      void p.then((res) => {
        try {
          const url = res.url || (typeof args[0] === "string" ? args[0] : (args[0] as Request)?.url ?? String(args[0]));
          const ct = res.headers.get("content-type") ?? "";
          if (!res.ok || !maybeInteresting(url, ct)) return;
          res.clone().text().then((t) => handleBody(url, ct, t, "fetch", post), () => undefined);
        } catch { /* never break the page */ }
      }, () => undefined);
      return p;
    };
    win.fetch = disguise(patched as typeof win.fetch, origFetch);
  }

  const XHR = win.XMLHttpRequest;
  if (XHR?.prototype) {
    const origOpen = XHR.prototype.open;
    const origSend = XHR.prototype.send;
    const urls = new WeakMap<XMLHttpRequest, string>();
    const open = function open(this: XMLHttpRequest, ...a: unknown[]) {
      try { urls.set(this, String(a[1])); } catch { /* ignore */ }
      return (origOpen as (...x: unknown[]) => void).apply(this, a);
    };
    const send = function send(this: XMLHttpRequest, ...a: unknown[]) {
      const xhr = this;
      xhr.addEventListener("load", () => {
        try {
          const url = xhr.responseURL || urls.get(xhr) || "";
          const ct = xhr.getResponseHeader("content-type") ?? "";
          if (xhr.status < 200 || xhr.status >= 300 || !maybeInteresting(url, ct)) return;
          let text = "";
          if (xhr.responseType === "" || xhr.responseType === "text") text = xhr.responseText;
          else if (xhr.responseType === "json") text = JSON.stringify(xhr.response);
          else if (xhr.responseType === "arraybuffer" && xhr.response) text = new TextDecoder().decode(xhr.response as ArrayBuffer);
          else return;
          handleBody(url, ct, text, "xhr", post);
        } catch { /* ignore */ }
      });
      return (origSend as (...x: unknown[]) => void).apply(this, a);
    };
    XHR.prototype.open = disguise(open as typeof origOpen, origOpen);
    XHR.prototype.send = disguise(send as typeof origSend, origSend);
  }
}
