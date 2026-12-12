import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { DEFAULT_LAUNCH_SETTINGS, type LaunchSettings } from "../shared/ipc.js";

/** Tiny JSON file in userData; synchronous so it can be read before `app.ready` (launch flags). */
export class LaunchSettingsStore {
  readonly file: string;
  constructor(userDataDir: string) { this.file = join(userDataDir, "launch-settings.json"); }

  load(): LaunchSettings {
    try {
      const j = JSON.parse(readFileSync(this.file, "utf8")) as Partial<LaunchSettings>;
      return { ...DEFAULT_LAUNCH_SETTINGS, ...j };
    } catch { return { ...DEFAULT_LAUNCH_SETTINGS }; }
  }

  save(s: LaunchSettings): LaunchSettings {
    mkdirSync(dirname(this.file), { recursive: true });
    writeFileSync(this.file, JSON.stringify(s, null, 2));
    return s;
  }
}
