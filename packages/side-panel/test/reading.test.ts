import { describe, expect, it } from "vitest";
import { cyrillicToLatin, kanaToRomaji, latinPunct, readingFor, rubySpan, showsReading } from "../src/reading.js";

describe("readings", () => {
  it("romaji (Hepburn)", () => {
    expect(kanaToRomaji("ネコ")).toBe("neko");
    expect(kanaToRomaji("きょう")).toBe("kyou");
    expect(kanaToRomaji("しゃしん")).toBe("shashin");
    expect(kanaToRomaji("がっこう")).toBe("gakkou");
    expect(kanaToRomaji("まっちゃ")).toBe("matcha");
    expect(kanaToRomaji("コーヒー")).toBe("koohii");
    expect(kanaToRomaji("きんえん")).toBe("kin'en");
    expect(kanaToRomaji("ファン")).toBe("fan");
  });
  it("per language", () => {
    const w = (surface: string, reading?: string) => ({ surface, isWord: true, ...(reading ? { reading } : {}) });
    expect(readingFor("ja", w("猫", "ネコ"), "native")).toBe("ねこ");
    expect(readingFor("ja", w("猫", "ネコ"), "roman")).toBe("neko");
    expect(readingFor("ja", w("ねこ"), "native")).toBeUndefined();
    expect(readingFor("ja", w("ねこ"), "roman")).toBe("neko");
    expect(readingFor("ja", w("は"), "roman")).toBe("wa");
    expect(readingFor("zh", w("你好", "nǐ hǎo"), "roman")).toBe("nǐ hǎo");
    expect(readingFor("ko", w("참여자", "chamyeoja"), "native")).toBe("chamyeoja");
    expect(readingFor("ru", w("Привет"), "roman")).toBe("Privet");
    expect(readingFor("de", w("Haus"), "roman")).toBeUndefined();
    expect(cyrillicToLatin("щука")).toBe("shchuka");
    // grammatical endings / particles are not "words" but still get romanized
    expect(readingFor("ko", { surface: "지", reading: "ji", isWord: false }, "roman")).toBe("ji");
    expect(readingFor("ko", { surface: "?", isWord: false }, "roman")).toBeUndefined();
  });
  it("furigana only over the kanji", () => {
    expect(rubySpan("好き", "すき")).toEqual([0, 1, "す"]);
    expect(rubySpan("お茶", "おちゃ")).toEqual([1, 2, "ちゃ"]);
    expect(rubySpan("猫", "ねこ")).toEqual([0, 1, "ねこ"]);
    expect(rubySpan("食べる", "たべる")).toEqual([0, 1, "た"]);
  });
  it("CJK punctuation → Latin", () => {
    expect(latinPunct("。")).toBe(".");
    expect(latinPunct("？")).toBe("?");
    expect(latinPunct("?")).toBeUndefined();
  });
  it("modes", () => {
    expect(showsReading("unknown", "known")).toBe(false);
    expect(showsReading("unknown", "learning")).toBe(true);
    expect(showsReading("all", "known")).toBe(true);
    expect(showsReading("off", "unknown")).toBe(false);
  });
});
