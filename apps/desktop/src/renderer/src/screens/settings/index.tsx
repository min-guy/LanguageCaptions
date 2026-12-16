import { collectModules } from "@lla/adapters-core";
import type { ComponentType } from "react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router";

export const route = { label: "Settings", order: 6 };
export { ModelsSection } from "./models";

interface SectionModule { default: ComponentType; section: { id: string; label: string; order: number } }

/** Settings sections are auto-discovered from `settings/<section>/index.tsx` (working rule 6). */
export function sections(): SectionModule[] {
  const glob = import.meta.glob<SectionModule>("./*/index.tsx", { eager: true });
  return collectModules(glob).map((m) => m.module).filter((m) => m.section).sort((a, b) => a.section.order - b.section.order);
}

export default function SettingsScreen() {
  const all = sections();
  const [params] = useSearchParams();
  const wanted = params.get("section");
  const [active, setActive] = useState(all.find((s) => s.section.id === wanted)?.section.id ?? all[0]?.section.id ?? "general");
  useEffect(() => { if (wanted && all.some((s) => s.section.id === wanted)) setActive(wanted); }, [wanted]); // eslint-disable-line react-hooks/exhaustive-deps
  const Current = all.find((s) => s.section.id === active)?.default;
  return (
    <div className="settings">
      <div className="page-head"><h1>Settings</h1></div>
      <nav className="pills" role="tablist">
        {all.map((s) => (
          <button key={s.section.id} role="tab" aria-selected={active === s.section.id} className={active === s.section.id ? "active" : ""}
            onClick={() => setActive(s.section.id)}>{s.section.label}</button>
        ))}
      </nav>
      <div className="settings-body">{Current && <Current />}</div>
    </div>
  );
}
