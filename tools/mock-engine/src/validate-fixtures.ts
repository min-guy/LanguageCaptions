import { readdirSync } from "node:fs";
import { join } from "node:path";
import { FIXTURES_DIR } from "./paths.js";
import { LEARNING_LANGS, loadEpisode, readFixture } from "./fixtures.js";
import { validate } from "./schemas.js";

let failures = 0;
function check(label: string, schema: string, data: unknown): void {
  const r = validate(schema, data);
  if (!r.ok) { failures++; console.error(`FAIL ${label} (${schema})\n  ${r.errors.slice(0, 8).join("\n  ")}`); }
}

for (const lang of LEARNING_LANGS) {
  const ep = loadEpisode(lang);
  check(`episodes/${lang}/media.json`, "MediaRef", ep.media);
  check(`episodes/${lang}/track.json`, "SubtitleTrack", ep.track);
  for (const [k, v] of Object.entries(ep.lookups)) check(`episodes/${lang}/lookups.json#${k}`, "LookupResult", v);
  // extra consistency checks the schema cannot express
  for (const cue of ep.track.cues) {
    for (const t of cue.tokens) {
      if (cue.text.slice(t.start, t.end) !== t.surface) { failures++; console.error(`FAIL ${cue.id}: token offsets do not match surface "${t.surface}"`); }
    }
  }
}
check("hardware.json", "HardwareProfile", readFixture("hardware.json"));
check("models.json", "ModelsResponse", readFixture("models.json"));
check("settings.json", "Settings", readFixture("settings.json"));
check("jobs.json", "JobsResponse", readFixture("jobs.json"));
check("vocab.json", "VocabResponse", readFixture("vocab.json"));
check("stats.json", "StatsResponse", readFixture("stats.json"));
check("offline.json", "OfflineStatus", readFixture("offline.json"));
check("media.json", "MediaListResponse", readFixture("media.json"));
for (const [id, d] of Object.entries(readFixture<Record<string, unknown>>("media-details.json"))) check(`media-details.json#${id}`, "MediaDetail", d);
for (const c of readFixture<unknown[]>("review.json")) check(`review.json#${(c as { id: string }).id}`, "Card", c);

const subs = readdirSync(join(FIXTURES_DIR, "subtitles"));
if (subs.length < 5) { failures++; console.error("FAIL fixtures/subtitles has too few files"); }

if (failures) { console.error(`\n${failures} fixture problem(s)`); process.exit(1); }
console.log("All fixtures validate against contracts/schema.");
