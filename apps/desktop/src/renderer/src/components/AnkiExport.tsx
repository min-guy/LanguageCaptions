import { useState } from "react";
import { useEngine } from "../lib/engine";

/** 8E: export cards to Anki (.apkg file, or straight into a running Anki via AnkiConnect). */
export function AnkiExport({ lang }: { lang?: string }) {
  const { client } = useEngine();
  const [msg, setMsg] = useState("");
  const run = async (kind: "anki" | "ankiconnect") => {
    if (!client) return;
    setMsg("Exporting…");
    try {
      const r = await client.request<{ path?: string; notes?: number; added?: number; skipped?: number }>("POST", `/export/${kind}`, { body: { lang } });
      setMsg(kind === "anki" ? `Saved ${r.notes} notes to ${r.path}` : `Added ${r.added} notes to Anki (${r.skipped} already there)`);
    } catch (e) { setMsg((e as Error).message); }
  };
  return (
    <span className="anki-export">
      <button onClick={() => void run("anki")}>Export .apkg</button>
      <button onClick={() => void run("ankiconnect")} title="Needs Anki running with the AnkiConnect add-on">Send to Anki</button>
      {msg && <small className="dim"> {msg}</small>}
    </span>
  );
}
