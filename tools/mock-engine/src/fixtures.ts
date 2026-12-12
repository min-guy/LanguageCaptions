/** Loads the JSON fixtures the mock engine serves. */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { FIXTURES_DIR } from "./paths.js";

export const LEARNING_LANGS = ["ja", "ko", "zh", "vi", "de", "ru"] as const;
export const readFixture = <T = any>(rel: string): T => JSON.parse(readFileSync(join(FIXTURES_DIR, rel), "utf8")) as T;
export const loadEpisode = (lang: string) => ({
  media: readFixture(`episodes/${lang}/media.json`),
  track: readFixture(`episodes/${lang}/track.json`),
  lookups: readFixture<Record<string, any>>(`episodes/${lang}/lookups.json`),
});
