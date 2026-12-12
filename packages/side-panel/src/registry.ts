import { collectModules } from "@lla/adapters-core";
import type { ModeDefinition, TabDefinition } from "./types.js";

// Auto-discovered (working rule 6): add a folder, no registry edits.
const tabGlob = import.meta.glob<{ default: TabDefinition }>("./tabs/*/index.tsx", { eager: true });
const modeGlob = import.meta.glob<{ default: ModeDefinition }>("./modes/*/index.ts", { eager: true });

export const TABS: TabDefinition[] = collectModules(tabGlob)
  .map((m) => m.module.default)
  .filter(Boolean)
  .sort((a, b) => a.order - b.order);

export const MODES: ModeDefinition[] = collectModules(modeGlob)
  .map((m) => m.module.default)
  .filter(Boolean)
  .sort((a, b) => a.order - b.order);
