import { fromHost, hostDownloadPage, isVideoDownload, type HostPage, type StepResult } from "../../../download/hostdl.js";
import type { BackgroundContext } from "../../context.js";
import { panelEvent } from "../../router.js";
import { env } from "../../../shared/protocol.js";

/** A host download page, or (kind "button") the site's own Download button in one frame of the watched page. */
type Offer = HostPage & { kind?: "page" | "button"; frameId?: number; label?: string };
/** Which offer wins when a tab has several: a host page checked by hand, then a site button, then a guessed page. */
const rank = (o: Offer) => (o.kind === "button" ? 1 : o.verified ? 0 : 2);

export interface HostDlResult { ok: boolean; error?: string; jobId?: string; file?: string }

interface Run {
  sourceTab: number;
  helperTab: number;
  page: string;
  ruleId: number;
  /** The site's own button, pressed in the user's tab: never closed, no blocking rule. */
  inPlace: boolean;
  clicked: boolean;
  downloadId?: number;
  resolve(r: HostDlResult): void;
  timer: ReturnType<typeof setTimeout>;
}

/** Started downloads must begin within this long after the last button press, and finish within the overall limit. */
const START_GRACE_MS = 90_000;
const OVERALL_MS = 30 * 60_000;

/**
 * Downloads the extension started for a host page, by download id. Kept in storage.session because the MV3 worker
 * is stopped while a long download runs (no events for minutes) and its memory goes with it: on 2026-12-16 an
 * 11-minute episode finished in ~/Downloads and was never handed to the engine. A finished download found here is
 * moved into the library whether or not the run that started it is still in memory.
 */
const PENDING_KEY = "hostdl.pending";
const PENDING_MAX_AGE_MS = 12 * 60 * 60_000;
interface Pending { sourceTab: number; at: number }
type PendingMap = Record<string, Pending>;
const readPending = async (): Promise<PendingMap> => ((await chrome.storage.session.get(PENDING_KEY))[PENDING_KEY] as PendingMap | undefined) ?? {};
const writePending = (m: PendingMap) => chrome.storage.session.set({ [PENDING_KEY]: m });
async function addPending(id: number, sourceTab: number) { const m = await readPending(); m[id] = { sourceTab, at: Date.now() }; await writePending(m); }
/** Removes and returns the entry, so a download is handed over once even if two events race. */
async function takePending(id: number): Promise<Pending | undefined> {
  const m = await readPending(); const p = m[id];
  if (p) { delete m[id]; await writePending(m); }
  return p;
}

/**
 * Save a video through its host's download page (see download/hostdl.ts). The page opens in a background tab where
 * third-party scripts and frames are blocked (ad networks, pop-unders) and any tab it tries to open is closed at
 * once; the host's own buttons are pressed by the content script, the resulting video file is taken from Brave's
 * downloads and moved into the library by the engine (POST /library/add with move).
 */
export function setup({ router, engine }: BackgroundContext): void {
  const offers = new Map<number, Offer>();
  const runs = new Map<number, Run>(); // by helper tab
  let nextRule = 9000;
  const client = () => (engine.status.state === "open" ? engine.client : null);

  // A frame says it may be a host player; its real URL is read from the browser, not taken from the page.
  router.on("hostdl.offer", async (m, from) => {
    if (from.kind !== "frame" || from.tabId === undefined) return null;
    const frameId = from.frameId ?? 0;
    const f = await chrome.webNavigation.getFrame({ tabId: from.tabId, frameId }).catch(() => null);
    const p = (m.payload ?? {}) as { kind?: string; label?: string };
    let offer: Offer | null = null;
    if (p.kind === "button") {
      const u = f?.url ? (() => { try { return new URL(f.url); } catch { return null; } })() : null;
      if (u && /^https?:$/.test(u.protocol)) {
        offer = { kind: "button", host: u.hostname.replace(/^www\./, ""), page: u.href, verified: true, frameId,
          label: String(p.label ?? "Download").slice(0, 40) };
      }
    } else if (f?.url) {
      const hp = hostDownloadPage(f.url);
      if (hp) offer = { ...hp, kind: "page" };
    }
    const have = offers.get(from.tabId);
    if (offer && !runs.has(from.tabId) && (!have || rank(offer) <= rank(have))) offers.set(from.tabId, offer);
    return { ok: !!offer };
  });
  router.on("hostdl.available", (m, from) => (from.kind === "frame" ? null : offers.get((m.payload as { tabId: number }).tabId) ?? null));
  chrome.webNavigation?.onCommitted?.addListener((d) => { if (d.frameId === 0 && !runs.has(d.tabId)) offers.delete(d.tabId); });

  const finish = (run: Run, r: HostDlResult) => {
    if (!runs.has(run.helperTab)) return;
    runs.delete(run.helperTab);
    clearTimeout(run.timer);
    if (!run.inPlace) {
      void chrome.declarativeNetRequest.updateSessionRules({ removeRuleIds: [run.ruleId] }).catch(() => undefined);
      void chrome.tabs.remove(run.helperTab).catch(() => undefined);
    }
    router.toPanels(panelEvent("hostdl.finished", r), run.sourceTab);
    run.resolve(r);
  };
  const say = (run: Run, stage: string, pct?: number) => router.toPanels(panelEvent("hostdl.progress", { stage, ...(pct !== undefined ? { pct } : {}) }), run.sourceTab);

  router.on("hostdl.start", async (m, from) => {
    if (from.kind === "frame") return { ok: false, error: "forbidden" };
    const tabId = (m.payload as { tabId: number }).tabId;
    const offer = offers.get(tabId);
    if (!offer) return { ok: false, error: "No host download page was found for this video." };
    if ([...runs.values()].some((r) => r.sourceTab === tabId)) return { ok: false, error: "A host download is already running for this tab." };
    // FlixCloud's download page hands out a link to the original file: the engine reads it from the page's data
    // and fetches the file itself (engine app/media/hosts.py), without opening the page, pressing its buttons or
    // waiting on its countdown. The link is tied to this computer's address, so the engine, on this computer,
    // asks for it right before the download.
    const c = client();
    if (offer.kind !== "button" && offer.verified && offer.host === "FlixCloud" && c) {
      const tab = await chrome.tabs.get(tabId).catch(() => undefined);
      try {
        const r = await c.request<{ jobId: string }>("POST", "/downloads", { body: {
          strategy: "captured", streamUrl: offer.page, pageUrl: tab?.url ?? offer.page, headers: { "User-Agent": navigator.userAgent },
          ...(tab?.title ? { title: tab.title } : {}),
        } });
        return { ok: true, jobId: r.jobId };
      } catch (e) { return { ok: false, error: `The engine couldn't start the download: ${(e as Error).message}` }; }
    }
    if (offer.kind === "button") {
      // The site's own button, in the page being watched: pressed where it is. Pop-ups it opens meanwhile are
      // closed (below), and known pop-under networks are blocked for every page (rules/popunder.json).
      return new Promise<HostDlResult>((resolve) => {
        const run: Run = { sourceTab: tabId, helperTab: tabId, page: offer.page, ruleId: -1, inPlace: true, clicked: false, resolve,
          timer: setTimeout(() => finish(run, { ok: false, error: "The site's download took too long." }), OVERALL_MS) };
        runs.set(tabId, run);
        say(run, `Pressing ${offer.host}'s ${offer.label ?? "Download"} button`);
        chrome.tabs.sendMessage(tabId, env("hostdl.runButton", {}), { frameId: offer.frameId ?? 0 })
          .catch((e: Error) => finish(run, { ok: false, error: `Couldn't reach the page: ${e.message}. Reload it and try again.` }));
      });
    }
    // Its own small, unfocused window rather than a background tab: browsers pause animation in hidden tabs, and
    // the host's page waits on that before it swaps its buttons (the 2026-12-16 run never got past the first one).
    const win = await chrome.windows.create({ url: "about:blank", type: "popup", focused: false, width: 520, height: 640 });
    const tab = win?.tabs?.[0];
    if (!tab?.id) return { ok: false, error: "Couldn't open the host's download page." };
    const ruleId = nextRule++;
    // Only the host's own scripts and frames run in this tab: ad networks and pop-under libraries are third-party.
    await chrome.declarativeNetRequest.updateSessionRules({
      addRules: [{ id: ruleId, priority: 1, action: { type: chrome.declarativeNetRequest.RuleActionType.BLOCK },
        condition: { tabIds: [tab.id!], domainType: chrome.declarativeNetRequest.DomainType.THIRD_PARTY,
          resourceTypes: [chrome.declarativeNetRequest.ResourceType.SCRIPT, chrome.declarativeNetRequest.ResourceType.SUB_FRAME] } }],
    });
    return new Promise<HostDlResult>((resolve) => {
      const run: Run = { sourceTab: tabId, helperTab: tab.id!, page: offer.page, ruleId, inPlace: false, clicked: false, resolve,
        timer: setTimeout(() => finish(run, { ok: false, error: "The host's download took too long." }), OVERALL_MS) };
      runs.set(tab.id!, run);
      say(run, "Opening the host's download page");
      void chrome.tabs.update(tab.id!, { url: offer.page });
    });
  });

  // The helper tab's page asks whether it should press the buttons.
  router.on("hostdl.role", (_m, from) => (from.kind === "frame" && from.frameId === 0 && from.tabId !== undefined && runs.has(from.tabId) && !runs.get(from.tabId)!.inPlace ? { run: true } : null));
  router.on("hostdl.step", (m, from) => {
    const run = from.tabId !== undefined ? runs.get(from.tabId) : undefined;
    const name = (m.payload as { name: string }).name;
    if (run) say(run, name === "get link" ? "Waiting for the host to prepare the file" : name === "open" ? "Confirming the site's download" : "Starting the download");
    return { ok: true };
  });
  router.on("hostdl.clicked", (m, from) => {
    const run = from.tabId !== undefined ? runs.get(from.tabId) : undefined;
    if (!run) return { ok: false };
    const r = m.payload as StepResult;
    if (!r.ok) { finish(run, { ok: false, error: run.page.includes("/d/") && r.clicked.length === 0 ? `${r.error} (${new URL(run.page).hostname} may not offer downloads this way.)` : r.error }); return { ok: true }; }
    run.clicked = true;
    clearTimeout(run.timer);
    run.timer = setTimeout(() => { if (run.downloadId === undefined) finish(run, { ok: false, error: "The host's page didn't start a download." }); }, START_GRACE_MS);
    return { ok: true };
  });

  // Anything the helper tab tries to open (pop-ups, pop-unders) is closed straight away.
  chrome.tabs.onCreated.addListener((t) => { if (t.openerTabId !== undefined && runs.has(t.openerTabId) && t.id !== undefined) void chrome.tabs.remove(t.id).catch(() => undefined); });
  chrome.tabs.onRemoved.addListener((t) => {
    const run = runs.get(t);
    if (run) finish(run, { ok: false, error: "The host's download page was closed." });
    offers.delete(t);
  });

  // After the last button the host usually navigates the tab to its file server; an error page there (e.g. 502
  // "Upstream error" from dl.spacedl.top on 2026-12-16) means no download is coming: say so at once.
  chrome.webRequest?.onCompleted?.addListener((d) => {
    const run = runs.get(d.tabId);
    if (!run?.clicked || run.downloadId !== undefined || d.statusCode < 400) return;
    finish(run, { ok: false, error: `The host's file server failed (HTTP ${d.statusCode} from ${new URL(d.url).hostname}). This is on the host's side; try again later.` });
  }, { urls: ["<all_urls>"], types: ["main_frame" as chrome.webRequest.ResourceType] });

  // The page's own download may stop at Brave's "Save as" dialog (a browser setting an extension can't change for
  // page downloads). So the extension takes it over: cancel the page's download and fetch the same link the host
  // just issued itself, with saveAs: false (no dialog, straight into the Downloads folder, the host's file name).
  chrome.downloads.onCreated.addListener((item) => {
    if (item.byExtensionId === chrome.runtime.id) return; // our own restart, tracked by its id below
    const run = [...runs.values()].find((r) => r.downloadId === undefined && fromHost(r.page, item));
    if (!run) return;
    run.downloadId = -1; // claimed; the real id follows
    clearTimeout(run.timer);
    run.timer = setTimeout(() => finish(run, { ok: false, error: "The host's download took too long." }), OVERALL_MS);
    const url = item.finalUrl || item.url;
    if (/^(blob|data):/i.test(url)) {
      // The page built the file itself (e.g. joined the stream's pieces in the page): only the page can read
      // that URL, so its download is kept as it is (if the browser asks where to save it, the user answers).
      run.downloadId = item.id;
      void addPending(item.id, run.sourceTab);
      say(run, "Saving the site's download", 0);
      return;
    }
    void (async () => {
      await chrome.downloads.cancel(item.id).catch(() => undefined);
      await chrome.downloads.erase({ id: item.id }).catch(() => undefined);
      await new Promise((ok) => setTimeout(ok, 1000)); // let the host's server let go of the cancelled transfer
      try {
        run.downloadId = await chrome.downloads.download({ url, saveAs: false, conflictAction: chrome.downloads.FilenameConflictAction.UNIQUIFY });
        await addPending(run.downloadId, run.sourceTab);
        say(run, "Downloading from the host", 0);
      } catch (e) { finish(run, { ok: false, error: `Couldn't start the host's download: ${(e as Error).message}` }); }
    })();
  });
  /** Waits for the engine socket (a worker woken by the download's last event starts with it closed). */
  const engineClient = () => new Promise<ReturnType<typeof client>>((resolve) => {
    if (client()) { resolve(client()); return; }
    void engine.start();
    const off = engine.onStatus(() => { if (client()) { off(); clearTimeout(t); resolve(client()); } });
    const t = setTimeout(() => { off(); resolve(client()); }, 20_000);
  });

  /** A finished (or failed) download of ours: move it into the library, then tell the run or its side panel. */
  const settling = new Set<number>();
  const settle = async (id: number) => {
    if (settling.has(id)) return;
    settling.add(id);
    try { await settleOnce(id); } finally { settling.delete(id); }
  };
  const settleOnce = async (id: number) => {
    const run = [...runs.values()].find((r) => r.downloadId === id);
    const [item] = await chrome.downloads.search({ id });
    if (!item || (item.state !== "complete" && item.state !== "interrupted")) return;
    const pending = await takePending(id);
    if (!run && !pending) return; // not ours, or already handed over
    const done = (r: HostDlResult) => {
      if (run) finish(run, r);
      else router.toPanels(panelEvent("hostdl.finished", r), pending!.sourceTab);
    };
    if (item.state === "interrupted") { done({ ok: false, error: `The host's download stopped (${item.error ?? "interrupted"}).` }); return; }
    if (!isVideoDownload(item)) { done({ ok: false, error: `The host sent ${item.filename.split(/[\\/]/).pop()}, which isn't a video; it was not added.` }); return; }
    const c = await engineClient();
    if (!c) { done({ ok: false, error: `Downloaded to ${item.filename}, but the engine is offline: add it with Library → ＋ Add videos.`, file: item.filename }); return; }
    try {
      const r = await c.request<{ jobIds: string[] }>("POST", "/library/add", { body: { sources: [item.filename], folder: "", move: true } });
      done({ ok: true, jobId: r.jobIds[0], file: item.filename });
    } catch (e) { done({ ok: false, error: `Downloaded to ${item.filename}, but adding it failed: ${(e as Error).message}`, file: item.filename }); }
  };

  chrome.downloads.onChanged.addListener((d) => {
    if (d.state?.current === "complete" || d.state?.current === "interrupted") { void settle(d.id); return; }
    const run = [...runs.values()].find((r) => r.downloadId === d.id);
    if (!run) return;
    void chrome.downloads.search({ id: d.id }).then(([item]) => {
      if (item && item.totalBytes > 0) say(run, "Downloading from the host", Math.round((100 * item.bytesReceived) / item.totalBytes));
    });
  });

  // On every worker start: hand over downloads that finished while the worker was stopped, forget stale entries.
  void readPending().then(async (m) => {
    const now = Date.now();
    for (const [id, p] of Object.entries(m)) {
      if (now - p.at > PENDING_MAX_AGE_MS) { await takePending(Number(id)); continue; }
      await settle(Number(id));
    }
  }).catch(() => undefined);
}
