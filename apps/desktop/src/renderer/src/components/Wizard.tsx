import type { AssetsDownloadAllResponse, HardwareProfile, ModelInfo, OfflineStatus } from "@lla/shared-types";
import { useEffect, useState } from "react";
import { useEngine, useJobs } from "../lib/engine";
import { KIND_LABEL } from "../lib/availability";
import { ALL, TARGETS, langLabel } from "../lib/langs";
import { useSettings } from "../lib/settings";
import { applySelections, recommendedModels, startModelDownloads, summarizeJobs } from "../lib/setup";
import { BrowserConnection } from "./BrowserConnection";
import { ProgressBar } from "./ProgressBar";
import { SeedWords } from "./SeedWords";

export const STEPS = ["Hardware", "Languages", "Models", "Download", "Dictionaries", "Known words", "Browser"] as const;

/** Setup wizard: hardware probe -> languages -> recommended models -> download -> dictionaries -> known words -> pair extension (A9.3). */
export function Wizard({ onDone }: { onDone(): void }) {
  const { client, info } = useEngine();
  const jobs = useJobs(client);
  const [step, setStep] = useState(0);
  const [hw, setHw] = useState<HardwareProfile>();
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [modelJobs, setModelJobs] = useState<string[]>([]);
  const [assetJobs, setAssetJobs] = useState<AssetsDownloadAllResponse>();
  const [offline, setOffline] = useState<OfflineStatus>();
  const [error, setError] = useState<string>();
  const { settings, save } = useSettings();
  const targets = settings?.targetLangs ?? [];

  const guard = async (fn: () => Promise<void>) => { try { setError(undefined); await fn(); } catch (e) { setError((e as Error).message); } };
  const picks = recommendedModels(models);

  useEffect(() => {
    if (!client) return;
    void guard(async () => {
      setHw(await client.hardware());
      setModels((await client.models()).models);
    });
  }, [client]);

  const refreshModels = () => client && guard(async () => setModels((await client.models()).models));
  const modelSum = summarizeJobs(modelJobs, jobs);
  const assetSum = summarizeJobs(assetJobs?.jobIds ?? [], jobs);

  const startModels = () => client && guard(async () => { setModelJobs(await startModelDownloads(client, picks)); setStep(3); });
  useEffect(() => {
    if (step === 3 && client && modelSum.finished && modelSum.failed === 0) {
      void guard(async () => { await refreshModels(); });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, modelSum.finished]);

  const finishModels = () => client && guard(async () => {
    const fresh = (await client.models()).models;
    setModels(fresh);
    await applySelections(client, recommendedModels(fresh).filter((m) => m.installed));
    setStep(4);
  });
  const startAssets = () => client && guard(async () => {
    setAssetJobs(await client.downloadAllAssets());
    setOffline(await client.offlineStatus());
  });
  useEffect(() => {
    if (client && assetJobs && assetSum.finished) void client.offlineStatus().then(setOffline).catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [assetSum.finished]);

  if (!client) return <p>Waiting for the engine ({info.status})...</p>;

  return (
    <div className="wizard">
      <ol className="steps">{STEPS.map((s, i) => <li key={s} aria-current={i === step ? "step" : undefined} className={i < step ? "done" : ""}>{s}</li>)}</ol>
      {error && <p role="alert" className="error">{error}</p>}

      {step === 0 && (
        <section aria-label="Hardware">
          <h2>Hardware check</h2>
          {!hw ? <p>Probing...</p> : (
            <dl>
              <dt>GPU</dt><dd>{hw.gpu ? `${hw.gpu.name} (${hw.gpu.vramTotalGb} GB VRAM)` : "none"}</dd>
              <dt>RAM</dt><dd>{hw.ramTotalGb} GB ({hw.ramBudgetGb} GB usable for models)</dd>
              <dt>Disk free</dt><dd>{hw.diskFreeGb} GB</dd>
              <dt>Profile</dt><dd data-testid="profile">{hw.profile}</dd>
            </dl>
          )}
          <button disabled={!hw} onClick={() => setStep(1)}>Next</button>
        </section>
      )}

      {step === 1 && (
        <section aria-label="Languages">
          <h2>What are you learning?</h2>
          <fieldset>
            <legend>I'm learning (pick at least one)</legend>
            {TARGETS.map((l) => (
              <label key={l}><input type="checkbox" checked={targets.includes(l)}
                onChange={(e) => void save({ targetLangs: e.target.checked ? [...targets, l] : targets.filter((x) => x !== l) })} /> {langLabel(l, settings?.helpLang ?? "en")}</label>
            ))}
          </fieldset>
          <label>Translations and definitions in{" "}
            <select aria-label="Help language" value={settings?.helpLang ?? "en"} onChange={(e) => void save({ helpLang: e.target.value as never })}>
              {ALL.map((l) => <option key={l} value={l}>{langLabel(l, settings?.helpLang ?? "en")}</option>)}
            </select>
          </label>
          <button onClick={() => setStep(0)}>Back</button>
          <button disabled={!targets.length} onClick={() => setStep(2)}>Next</button>
        </section>
      )}

      {step === 2 && (
        <section aria-label="Recommended models">
          <h2>Recommended models</h2>
          <ul>{picks.map((m) => <li key={m.entry.id}>{KIND_LABEL[m.entry.kind]}: <b>{m.entry.label ?? m.entry.id}</b> {m.installed ? "(installed)" : `(${m.entry.file?.sizeGb ?? "?"} GB)`}</li>)}</ul>
          <button onClick={() => setStep(1)}>Back</button>
          <button onClick={() => void startModels()} disabled={!picks.length}>{picks.some((m) => !m.installed) ? "Download" : "Continue"}</button>
        </section>
      )}

      {step === 3 && (
        <section aria-label="Download">
          <h2>Downloading models</h2>
          <ProgressBar value={modelSum.progress} label="Model download progress" />
          <p>{modelSum.done}/{modelSum.total} finished{modelSum.failed ? `, ${modelSum.failed} failed` : ""}</p>
          <button disabled={!modelSum.finished} onClick={() => void finishModels()}>Next</button>
        </section>
      )}

      {step === 4 && (
        <section aria-label="Dictionaries">
          <h2>Dictionaries and offline assets</h2>
          {!assetJobs ? <button onClick={() => void startAssets()}>Download everything for offline use</button> : (
            <>
              <ProgressBar value={assetSum.progress} label="Asset download progress" />
              <p>{assetSum.done}/{assetSum.total} finished{assetJobs.totalSizeGb ? ` (${assetJobs.totalSizeGb} GB)` : ""}</p>
            </>
          )}
          {offline && <p data-testid="offline-status">{offline.fullyOffline ? "Everything works offline." : `${offline.features.filter((f) => f.available).length}/${offline.features.length} features work offline.`}</p>}
          <button onClick={() => setStep(5)} disabled={!!assetJobs && !assetSum.finished}>{assetJobs ? "Next" : "Skip"}</button>
        </section>
      )}

      {step === 5 && (
        <section aria-label="Known words">
          <h2>Words you already know</h2>
          <p>So the app doesn't treat words you know as new: take a one-minute quiz or pick your level, for each language.
            You can skip this and do it later in Settings → Languages.</p>
          {targets.map((l) => (
            <div key={l} className="card-box">
              <h3>{langLabel(l, settings?.helpLang ?? "en")}</h3>
              <SeedWords lang={l} />
            </div>
          ))}
          <button onClick={() => setStep(4)}>Back</button>
          <button onClick={() => setStep(6)}>Next</button>
        </section>
      )}

      {step === 6 && (
        <section aria-label="Browser connection">
          <h2>Connect your browser</h2>
          <p>The browser extension shows subtitles on video sites and sends your words here. You can also do this later in Settings → Browser.</p>
          <BrowserConnection />
          <button onClick={onDone}>Finish</button>
        </section>
      )}
    </div>
  );
}
