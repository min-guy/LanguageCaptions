/** Parse a text/event-stream body into the `data` payload of each event. */
export async function* parseSse(body: ReadableStream<Uint8Array>): AsyncGenerator<string> {
  const reader = body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true }).replace(/\r\n?/g, "\n");
      let i: number;
      while ((i = buf.indexOf("\n\n")) >= 0) {
        const data = eventData(buf.slice(0, i));
        buf = buf.slice(i + 2);
        if (data !== undefined) yield data;
      }
    }
    buf += dec.decode();
    const data = eventData(buf);
    if (data !== undefined) yield data;
  } finally {
    try { await reader.cancel(); } catch { /* already closed */ }
  }
}

function eventData(block: string): string | undefined {
  const lines: string[] = [];
  for (const line of block.split("\n")) {
    if (line.startsWith("data:")) lines.push(line.slice(5).replace(/^ /, ""));
  }
  return lines.length ? lines.join("\n") : undefined;
}
