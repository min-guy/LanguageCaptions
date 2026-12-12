import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, screen, within } from "@testing-library/react";
import type { HardwareProfile, ModelInfo } from "@lla/shared-types";
import { describe, expect, it, vi } from "vitest";
import { ModelList } from "../../src/renderer/src/components/ModelList";
import { modelBadge } from "../../src/renderer/src/lib/availability";

const fx = (n: string) => JSON.parse(readFileSync(resolve(process.cwd(), "../../fixtures", `${n}.json`), "utf8"));
const models = fx("models").models as ModelInfo[];
const hardware = fx("hardware") as HardwareProfile;

describe("model badges (A4.4)", () => {
  it("covers every status in the fixtures", () => {
    const statuses = new Set(models.map((m) => m.availability.status));
    expect(statuses.has("recommended")).toBe(true);
    expect(statuses.has("unavailable")).toBe(true);
  });
  it("greys out unavailable models with a reason and disables select", () => {
    const m = models.find((x) => x.availability.status === "unavailable")!;
    const b = modelBadge(m, hardware);
    expect(b).toMatchObject({ tone: "off", disabled: true });
    expect(b.tooltip).toBeTruthy();
    const onSelect = vi.fn();
    render(<ModelList models={[{ ...m, installed: true, selected: false }]} hardware={hardware} onSelect={onSelect} onDownload={() => undefined} />);
    const row = screen.getByTestId(`model-${m.entry.id}`);
    expect(row).toHaveAttribute("aria-disabled", "true");
    expect(within(row).getByRole("button")).toBeDisabled();
    expect(row).toHaveAttribute("title", b.tooltip);
  });
  it("shows the estimated speed on slower models and a Recommended badge", () => {
    const slower: ModelInfo = { ...models[0]!, availability: { status: "slower", recommended: false, estimatedTps: 6, placement: "cpu_offload" }, entry: { ...models[0]!.entry, kind: "llm" } };
    expect(modelBadge(slower, hardware)).toMatchObject({ label: "Runs slower ~6 tok/s", tone: "warn", disabled: false });
    expect(modelBadge(models.find((m) => m.availability.status === "recommended")!, hardware).label).toBe("Recommended");
  });
  it("synthesizes a reason when the engine gives none", () => {
    const m: ModelInfo = { ...models[0]!, availability: { status: "unavailable", recommended: false } };
    expect(modelBadge(m, hardware).tooltip).toMatch(/^Needs .* GB; this device has/);
  });
});
