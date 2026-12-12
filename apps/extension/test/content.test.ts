import { describe, expect, it } from "vitest";
import { parseMainMessage } from "../src/content/index.js";

describe("MAIN-world message validation (untrusted)", () => {
  const win = {};
  const good = { channel: "lla.main", v: 1, type: "hook.fetch", payload: { a: 1 } };
  it("accepts well-formed envelopes from the same window", () => {
    expect(parseMainMessage({ source: win, data: good }, win)).toMatchObject({ type: "hook.fetch" });
  });
  it("rejects foreign sources, bad channel/type, oversized payloads", () => {
    expect(parseMainMessage({ source: {}, data: good }, win)).toBeNull();
    expect(parseMainMessage({ source: win, data: { ...good, channel: "x" } }, win)).toBeNull();
    expect(parseMainMessage({ source: win, data: { ...good, type: "<script>" } }, win)).toBeNull();
    expect(parseMainMessage({ source: win, data: { ...good, payload: "x".repeat(1_100_000) } }, win)).toBeNull();
    expect(parseMainMessage({ source: win, data: "str" }, win)).toBeNull();
  });
});
