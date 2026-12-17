// Runs at document_start in every frame (like our MAIN-world content script). Records every byte a page's
// player hands to Media Source Extensions, per SourceBuffer, in append order.
(() => {
  if (typeof MediaSource === "undefined" || window.__cap) return;
  const cap = (window.__cap = { buffers: [], events: [] });
  const ids = new WeakMap();
  const add = MediaSource.prototype.addSourceBuffer;
  MediaSource.prototype.addSourceBuffer = function (mime) {
    const sb = add.call(this, mime);
    ids.set(sb, cap.buffers.length);
    cap.buffers.push({ mime, chunks: [], bytes: 0 });
    cap.events.push(["addSourceBuffer", mime]);
    return sb;
  };
  const append = SourceBuffer.prototype.appendBuffer;
  SourceBuffer.prototype.appendBuffer = function (data) {
    const id = ids.get(this);
    if (id !== undefined) {
      const u8 = data instanceof ArrayBuffer ? new Uint8Array(data) : new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
      const b = cap.buffers[id];
      b.chunks.push({ data: u8.slice(), tso: this.timestampOffset });
      b.bytes += u8.byteLength;
    }
    return append.call(this, data);
  };
  const remove = SourceBuffer.prototype.remove;
  SourceBuffer.prototype.remove = function (s, e) { cap.events.push(["remove", ids.get(this), s, e]); return remove.call(this, s, e); };
  // MSE in a worker would bypass this hook: note it if the page tries.
  const W = window.Worker;
  if (W) window.Worker = function (...a) { cap.events.push(["worker", String(a[0]).slice(0, 120)]); return new W(...a); };
  // EME: note it if the page asks for DRM keys (bytes would then be encrypted).
  const rmksa = navigator.requestMediaKeySystemAccess;
  if (rmksa) navigator.requestMediaKeySystemAccess = function (ks, c) { cap.events.push(["eme", ks]); return rmksa.call(this, ks, c); };
})();
