/** Settings → Languages: help language, target languages, per-language help overrides, known-word seeding. */
import { SeedWords } from "../../../components/SeedWords";
import type { Lang } from "@lla/shared-types";
import { useSettings } from "../../../lib/settings";

export const section = { id: "languages", label: "Languages", order: 2 };
export const TARGETS: Lang[] = ["ja", "ko", "zh", "vi", "de", "ru"];
export const ALL: Lang[] = [...TARGETS, "en"];
export const NAMES: Record<Lang, string> = { ja: "Japanese", ko: "Korean", zh: "Chinese", vi: "Vietnamese", de: "German", ru: "Russian", en: "English" };

export default function Languages() {
  const { settings, user, save } = useSettings();
  if (!settings) return <p>Loading…</p>;
  const targets = settings.targetLangs ?? [];
  const overrides = user.helpLangOverrides ?? {};
  return (
    <section aria-label="Languages">
      <h2>Languages</h2>
      <label>Help language (definitions, translations, explanations){" "}
        <select aria-label="Help language" value={settings.helpLang ?? "en"} onChange={(e) => void save({ helpLang: e.target.value as Lang })}>
          {ALL.map((l) => <option key={l} value={l}>{NAMES[l]}</option>)}
        </select>
      </label>
      <fieldset>
        <legend>I'm learning</legend>
        {TARGETS.map((l) => (
          <div key={l} className="row">
            <label><input type="checkbox" checked={targets.includes(l)}
              onChange={(e) => void save({ targetLangs: e.target.checked ? [...targets, l] : targets.filter((x) => x !== l) })} /> {NAMES[l]}</label>
            {targets.includes(l) && (
              <label><small>help language for {NAMES[l]}</small>{" "}
                <select aria-label={`Help language for ${NAMES[l]}`} value={overrides[l] ?? ""}
                  onChange={(e) => void save({}, { helpLangOverrides: { ...overrides, [l]: e.target.value || undefined } })}>
                  <option value="">(default)</option>
                  {ALL.filter((x) => x !== l).map((x) => <option key={x} value={x}>{NAMES[x]}</option>)}
                </select>
              </label>
            )}
            {targets.includes(l) && <SeedWords lang={l} />}
          </div>
        ))}
      </fieldset>
    </section>
  );
}
