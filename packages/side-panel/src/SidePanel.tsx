import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import type { Cue, Lang, SubtitleTrack, Token, WordState } from "@lla/shared-types";
import { findActiveCueIndex } from "@lla/engine-client";
import { Tabs, ThemeProvider } from "@lla/ui-kit";
import { ControlsBar } from "./ControlsBar.js";
import { GenerateMissing } from "./GenerateMissing.js";
import { Header } from "./Header.js";
import { ExplainDrawer, LookupDrawer, type ExplainData, type LookupData } from "./LookupDrawer.js";
import { matchHotkey, type HotkeyAction } from "./hotkeys.js";
import { MODES, TABS } from "./registry.js";
import { DEFAULT_SETTINGS, DEFAULT_SUB_STYLE, type SubStyle, type PanelContext, type PanelSettings, type PanelStats, type SidePanelProps } from "./types.js";
import { langLabel, lastStartedIndex, subtitleFormatFor, zhScriptOf } from "./utils.js";
import { latinPunct, readingFor, rubySpan, showsReading } from "./reading.js";

const EMPTY_CUES: readonly Cue[] = [];

export function SidePanel(props: SidePanelProps) {
  const { session, engine, host, controls, media, theme = "auto", hotkeyScope = "panel" } = props;
  const helpLang: Lang = props.helpLang ?? "en";
  const snapshot = useSyncExternalStore(session.subscribe, session.getSnapshot);

  // ---- settings
  const [settings, setSettings] = useState<PanelSettings>({ ...DEFAULT_SETTINGS, ...props.initialSettings });
  const onSettingsChange = props.onSettingsChange;
  const updateSettings = useCallback((patch: Partial<PanelSettings>) => {
    setSettings((s) => { const next = { ...s, ...patch }; onSettingsChange?.(next); return next; });
  }, [onSettingsChange]);

  // ---- tracks
  const withCues = useMemo(() => snapshot.tracks.filter((t) => t.cues && t.cues.length > 0), [snapshot.tracks]);
  const [targetPick, setTargetPick] = useState<string | null>(null);
  const [translationId, setTranslationId] = useState<string | null>(null);
  // Choosing the spoken language in the header also switches to that language's subtitles (a file with many
  // embedded tracks otherwise kept showing its first one, e.g. Chinese, read as the chosen language). A track picked
  // by hand in the source picker wins until the language is changed again. When the video has no subtitles in the
  // chosen language, none are shown and the panel says so: another language's text read as this one is wrong
  // (2026-12-16: Japanese and Korean both showed the file's Chinese track).
  const spokenLang = props.spokenLang;
  // Chinese has two scripts, chosen as separate entries in the language menu (settings.zhScript).
  const zhScript = settings.zhScript ?? "simplified";
  useEffect(() => { setTargetPick(null); }, [spokenLang, zhScript]);
  const picked = withCues.find((t) => t.id === targetPick);
  const sameLang = spokenLang ? withCues.filter((t) => t.lang === spokenLang) : [];
  const inScript = spokenLang === "zh" ? sameLang.filter((t) => zhScriptOf(t) === zhScript) : sameLang;
  const otherScript = spokenLang === "zh" && sameLang.length > 0 && inScript.length === 0 && !picked;
  const inSpoken = inScript.length ? inScript : sameLang;
  const missingLang = !picked && spokenLang && withCues.length > 0 && inSpoken.length === 0 ? spokenLang : null;
  const track: SubtitleTrack | null = picked
    ?? (spokenLang ? inSpoken.find((t) => t.kind !== "mt") ?? inSpoken[0] ?? null
      : withCues.find((t) => t.kind !== "mt") ?? withCues[0] ?? null);
  const cues = track?.cues ?? EMPTY_CUES;
  // Language of the text being studied: the user's pick, else the track's, else the help language.
  const textLang = (props.spokenLang ?? (track?.lang && track.lang !== "und" ? track.lang : helpLang)) as Lang;
  const trTrack = translationId ? snapshot.tracks.find((t) => t.id === translationId) : undefined;

  // ---- word state
  const [overrides, setOverrides] = useState<Record<number, WordState>>({});
  const wordState = useCallback((t: Token): WordState => {
    if (t.lemmaId !== undefined) {
      const o = overrides[t.lemmaId] ?? snapshot.vocabStates[String(t.lemmaId)];
      if (o) return o;
    }
    return t.state ?? "unknown";
  }, [overrides, snapshot.vocabStates]);

  const stats: PanelStats = useMemo(() => {
    let words = 0, known = 0;
    const unknown = new Set<string | number>();
    for (const c of cues) {
      if (!c.tokens) continue;
      for (const t of c.tokens) {
        if (!t.isWord) continue;
        words++;
        const s = wordState(t);
        if (s === "known" || s === "ignored") known++;
        else if (s === "unknown") unknown.add(t.lemmaId ?? t.lemma);
      }
    }
    return { words, known, unknownLemmas: unknown.size, comprehension: words ? (known / words) * 100 : 0 };
  }, [cues, wordState]);

  // ---- clock -> active/anchor cue
  const [{ activeIndex, anchorIndex }, setIdx] = useState({ activeIndex: -1, anchorIndex: -1 });
  const compute = useCallback(() => {
    const t = session.currentTimeMs();
    const a = findActiveCueIndex(cues, t);
    const b = lastStartedIndex(cues, t);
    setIdx((p) => (p.activeIndex === a && p.anchorIndex === b ? p : { activeIndex: a, anchorIndex: b }));
  }, [session, cues]);
  useEffect(() => { compute(); }, [compute, snapshot]);
  useEffect(() => {
    const id = setInterval(compute, 100);
    return () => clearInterval(id);
  }, [compute]);

  // ---- translation
  const translationFor = useCallback((cue: Cue): string | undefined => {
    if (trTrack?.cues) {
      const mid = (cue.startMs + cue.endMs) / 2;
      const i = findActiveCueIndex(trTrack.cues, mid);
      return i >= 0 ? trTrack.cues[i]!.text : undefined;
    }
    return cue.translation;
  }, [trTrack]);

  // ---- actions
  const [mined, setMined] = useState<ReadonlySet<string>>(new Set());
  const [status, setStatus] = useState<string | null>(null);
  const pausedFor = useRef(-1);
  const playing = snapshot.playback ? !snapshot.playback.paused : false;
  const rate = snapshot.playback?.rate ?? 1;

  const seekToCue = useCallback((cue: Cue) => { controls.seek((cue.startMs + session.offsetMs) / 1000); }, [controls, session]);
  const replay = useCallback((cue: Cue) => { pausedFor.current = -1; seekToCue(cue); controls.play(); }, [controls, seekToCue]);

  const mine = useCallback((cue: Cue) => {
    const tr = translationFor(cue);
    engine.createCard({
      template: "sentence",
      sentence: cue.text,
      ...(tr ? { translation: tr } : {}),
      media: media ?? { mediaId: session.sessionId, source: "generic" },
      startMs: cue.startMs,
      endMs: cue.endMs,
    }).then(
      () => { setMined((m) => new Set(m).add(cue.id)); setStatus("Line mined"); },
      (e: unknown) => setStatus(`Mining failed: ${(e as Error)?.message ?? e}`),
    );
  }, [engine, media, session, translationFor]);

  // ---- saved phrases (multi-word expressions): highlighted in lines, saved as one vocabulary item + a cloze card
  const [phrases, setPhrases] = useState<readonly string[]>([]);
  // Stable across renders: a new function each render re-ran the phrase fetch below on every render, and each
  // answer caused another render (an endless stream of GET /phrases while a video was open).
  const requester = useMemo(() => (engine as { request?: <T>(m: string, p: string, o?: { body?: unknown }) => Promise<T> }).request?.bind(engine), [engine]);
  useEffect(() => {
    if (!requester || !textLang) return;
    let live = true;
    requester<{ items?: { text: string; state: string }[] }>("GET", `/phrases?lang=${encodeURIComponent(textLang)}`)
      .then((r) => {
        const items = Array.isArray(r?.items) ? r.items : [];
        if (live) setPhrases(items.filter((x) => x.state !== "ignored" && typeof x.text === "string").map((x) => x.text));
      }).catch(() => undefined);
    return () => { live = false; };
  }, [requester, textLang]);
  const savePhrase = useCallback((cue: Cue, text: string) => {
    if (!requester) return;
    const tr = translationFor(cue);
    requester<{ lemmaId: number; text: string }>("POST", "/phrases", { body: { lang: textLang, text } }).then((p) => {
      setPhrases((xs) => [...new Set([p.text, ...xs])].sort((a, b) => b.length - a.length));
      setStatus(`Phrase saved: ${p.text}`);
      return engine.createCard({
        template: "cloze", lemmaId: p.lemmaId, sentence: cue.text, ...(tr ? { translation: tr } : {}),
        media: media ?? { mediaId: session.sessionId, source: "generic" }, startMs: cue.startMs, endMs: cue.endMs,
      });
    }).catch((e: unknown) => setStatus(`Saving the phrase failed: ${(e as Error)?.message ?? e}`));
  }, [requester, textLang, engine, media, session, translationFor]);

  // ---- drawers
  const [lookup, setLookup] = useState<LookupData | null>(null);
  const [explainData, setExplainData] = useState<ExplainData | null>(null);
  const lookupSeq = useRef(0);
  const openLookup = useCallback((cue: Cue, tokenIndex: number) => {
    const seq = ++lookupSeq.current;
    setExplainData(null);
    setLookup({ cue, tokenIndex, status: "loading", result: null });
    engine.lookup({ lang: textLang, cueText: cue.text, tokenIndex, helpLang, sessionId: session.sessionId }).then(
      (result) => { if (seq === lookupSeq.current) setLookup({ cue, tokenIndex, status: "ok", result }); },
      (e: unknown) => { if (seq === lookupSeq.current) setLookup({ cue, tokenIndex, status: "error", result: null, error: (e as Error)?.message ?? String(e) }); },
    );
  }, [engine, textLang, helpLang, session.sessionId]);

  const explainAbort = useRef<AbortController | null>(null);
  const explain = useCallback((cue: Cue) => {
    explainAbort.current?.abort();
    const ac = new AbortController();
    explainAbort.current = ac;
    lookupSeq.current++;
    setLookup(null);
    setExplainData({ cue, status: "loading", text: "" });
    (async () => {
      try {
        let text = "";
        for await (const piece of engine.explain({ lang: textLang, cueText: cue.text, helpLang, mode: "explain", sessionId: session.sessionId }, ac.signal)) {
          text += piece;
          if (!ac.signal.aborted) setExplainData({ cue, status: "loading", text });
        }
        if (!ac.signal.aborted) setExplainData({ cue, status: "ok", text });
      } catch (e) {
        if (!ac.signal.aborted) setExplainData({ cue, status: "error", text: "", error: (e as Error)?.message ?? String(e) });
      }
    })();
  }, [engine, textLang, helpLang, session.sessionId]);
  useEffect(() => () => explainAbort.current?.abort(), []);

  const closeDrawers = useCallback(() => { explainAbort.current?.abort(); lookupSeq.current++; setLookup(null); setExplainData(null); }, []);

  const lookupToken = lookup?.result?.token;
  const setWord = useCallback((state: WordState) => {
    const id = lookupToken?.lemmaId;
    if (id === undefined) return;
    const prev = overrides[id];
    setOverrides((o) => ({ ...o, [id]: state }));
    engine.setWordState(id, state).catch((e: unknown) => {
      setOverrides((o) => { const n = { ...o }; if (prev) n[id] = prev; else delete n[id]; return n; });
      setStatus(`Could not save word state: ${(e as Error)?.message ?? e}`);
    });
  }, [engine, lookupToken, overrides]);
  const lookupState: WordState | null = lookupToken ? wordState(lookupToken) : null;

  // ---- mode
  const mode = MODES.find((m) => m.id === settings.mode) ?? MODES[0] ?? { id: "show", label: "Show", order: 0 };

  // ---- navigation
  const prev = useCallback(() => {
    const t = session.currentTimeMs();
    let i = anchorIndex;
    if (i >= 0 && t - cues[i]!.startMs <= 1000) i -= 1;
    pausedFor.current = -1;
    const c = cues[Math.max(0, i)];
    if (c) seekToCue(c);
  }, [anchorIndex, cues, session, seekToCue]);
  const next = useCallback(() => {
    const c = cues[anchorIndex + 1];
    pausedFor.current = -1;
    if (c) seekToCue(c);
  }, [anchorIndex, cues, seekToCue]);
  const playPause = useCallback(() => { if (playing) controls.pause(); else controls.play(); }, [playing, controls]);
  const setOffset = useCallback((d: number) => session.setOffset(session.offsetMs + d), [session]);

  // ---- loop the current line (7C)
  const loopCue = useRef<number>(-1);
  useEffect(() => {
    if (!settings.loop) { loopCue.current = -1; return; }
    const id = setInterval(() => {
      const pb = session.getSnapshot().playback;
      if (!pb || pb.paused) return;
      const t = session.currentTimeMs();
      const i = findActiveCueIndex(cues, t);
      if (loopCue.current < 0 && i >= 0) loopCue.current = i;
      const c = cues[loopCue.current];
      if (c && t >= c.endMs - 40) seekToCue(c);
    }, 40);
    return () => clearInterval(id);
  }, [settings.loop, session, cues, seekToCue]);

  // ---- auto-pause at the end of a line
  useEffect(() => {
    if (!settings.autoPause) return;
    const id = setInterval(() => {
      const pb = session.getSnapshot().playback;
      if (!pb || pb.paused) return;
      const t = session.currentTimeMs();
      const i = findActiveCueIndex(cues, t);
      const c = i >= 0 ? cues[i] : undefined;
      if (c && t >= c.endMs - 60 && pausedFor.current !== i) { pausedFor.current = i; controls.pause(); }
    }, 40);
    return () => clearInterval(id);
  }, [settings.autoPause, session, cues, controls]);

  // ---- pause on hover
  const hoverPaused = useRef(false);
  const onEnter = () => { if (settings.pauseOnHover && playing) { hoverPaused.current = true; controls.pause(); } };
  const onLeave = () => { if (hoverPaused.current) { hoverPaused.current = false; controls.play(); } };

  // ---- hotkeys
  const [selected, setSelected] = useState<{ cueId: string; tokenIndex: number } | null>(null);
  useEffect(() => { setSelected(lookup ? { cueId: lookup.cue.id, tokenIndex: lookup.tokenIndex } : null); }, [lookup]);
  const currentCue = activeIndex >= 0 ? cues[activeIndex] : anchorIndex >= 0 ? cues[anchorIndex] : undefined;
  const run = useRef<(a: HotkeyAction) => void>(() => {});
  run.current = (a) => {
    switch (a) {
      case "playPause": playPause(); break;
      case "prev": prev(); break;
      case "next": next(); break;
      case "replay": if (currentCue) replay(currentCue); break;
      case "autoPause": updateSettings({ autoPause: !settings.autoPause }); break;
      case "explain": if (currentCue) explain(currentCue); break;
      case "mine": if (currentCue) mine(currentCue); break;
      case "word1": setWord("unknown"); break;
      case "word2": setWord("learning"); break;
      case "word3": setWord("known"); break;
      case "word4": setWord("ignored"); break;
      case "toggleTranslation": updateSettings({ translation: !settings.translation }); break;
      case "cycleMode": { const i = MODES.findIndex((m) => m.id === mode.id); const n = MODES[(i + 1) % MODES.length]; if (n) updateSettings({ mode: n.id }); break; }
      case "offsetMinus": setOffset(-50); break;
      case "offsetPlus": setOffset(50); break;
      case "study": updateSettings({ study: !settings.study }); break;
    }
  };
  const onKey = (e: KeyboardEvent | React.KeyboardEvent) => {
    const a = matchHotkey(e, props.hotkeys);
    if (!a) return;
    e.preventDefault();
    run.current(a);
  };
  useEffect(() => {
    if (hotkeyScope !== "document") return;
    const h = (e: KeyboardEvent) => onKey(e);
    document.addEventListener("keydown", h);
    return () => document.removeEventListener("keydown", h);
  }, [hotkeyScope]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---- subtitle file
  const onFile = useCallback((file: File) => {
    if (props.onSubtitleFile) { props.onSubtitleFile(file); return; }
    file.text().then((body) => engine.uploadTrack(session.sessionId, {
      format: subtitleFormatFor(file.name), kind: "user_file", body, label: file.name,
      ...(track && track.lang !== "und" ? { lang: track.lang } : {}),
    })).then(() => setStatus(`Uploaded ${file.name}`), (e: unknown) => setStatus(`Upload failed: ${(e as Error)?.message ?? e}`));
  }, [props, engine, session.sessionId, track]);

  // ---- host hooks: current line for an on-video overlay, external lookups
  const { onActiveLine, onReady } = props;
  const activeCue = activeIndex >= 0 ? cues[activeIndex] : undefined;
  const lineTr = activeCue && settings.translation ? translationFor(activeCue) : undefined;
  const vMode = settings.videoReadings ?? "unknown";
  const vStyle = settings.readingStyle ?? "native";
  const subStyle = useMemo<SubStyle>(() => ({
    size: settings.subSize ?? DEFAULT_SUB_STYLE.size, width: settings.subWidth ?? DEFAULT_SUB_STYLE.width,
    pos: settings.subPos ?? DEFAULT_SUB_STYLE.pos, bg: settings.subBg ?? DEFAULT_SUB_STYLE.bg,
  }), [settings.subSize, settings.subWidth, settings.subPos, settings.subBg]);
  useEffect(() => {
    if (!onActiveLine) return;
    if (!activeCue) { onActiveLine(null); return; }
    onActiveLine({
      cueId: activeCue.id, lang: textLang, text: activeCue.text,
      ...(lineTr ? { translation: lineTr } : {}),
      tokens: (activeCue.tokens ?? []).map((t) => {
        const state = t.isWord ? wordState(t) : "known";
        const ruby = ((t.isWord ? showsReading(vMode, state) : vMode === "replace" || vMode === "all") ? readingFor(textLang, t, vStyle) : undefined)
          ?? (!t.isWord && vMode === "replace" && (vStyle === "roman" || textLang !== "ja") ? latinPunct(t.surface) : undefined);
        return {
          surface: t.surface, start: t.start, end: t.end, isWord: t.isWord, state,
          ...(t.reading && t.reading !== t.surface ? { reading: t.reading } : {}),
          ...(ruby ? { ruby, rubyAt: textLang === "ja" && vStyle === "native" ? rubySpan(t.surface, ruby) : [0, [...t.surface].length, ruby] as [number, number, string] } : {}),
        };
      }),
      ...(vMode !== "off" ? { rubyMode: vMode === "replace" ? "replace" as const : vMode === "hover" ? "hover" as const : "above" as const } : {}),
      style: subStyle,
    });
  }, [onActiveLine, activeCue, lineTr, textLang, wordState, vMode, vStyle, subStyle]);
  useEffect(() => {
    onReady?.({ openLookup: (cueId, i) => { const c = cues.find((x) => x.id === cueId); if (c) openLookup(c, i); }, updateSettings });
  }, [onReady, cues, openLookup, updateSettings]);

  // ---- tabs
  const ctx: PanelContext = {
    session, engine, host, controls, snapshot, track, cues, activeIndex, anchorIndex, settings, updateSettings, mode, stats, helpLang, textLang,
    mined, selected, translationFor, wordState, openLookup, seekToCue, replay, mine, explain,
    phrases, ...(requester ? { savePhrase } : {}),
  };
  const [tabId, setTabId] = useState("transcript");
  const tab = TABS.find((t) => t.id === tabId) ?? TABS[0];
  const Active = tab?.component;
  const tabItems = TABS.map((t) => { const b = t.badge?.(ctx); return b === undefined ? { id: t.id, label: t.label } : { id: t.id, label: t.label, badge: b }; });

  return (
    <ThemeProvider
      theme={theme}
      className="lla-panel"
      data-host={host}
      tabIndex={-1}
      style={{ width: settings.width, maxWidth: "100%" }}
      onKeyDown={hotkeyScope === "panel" ? onKey : undefined}
      onMouseEnter={onEnter}
      onMouseLeave={onLeave}
    >
      <Header
        title={media?.title ?? track?.label ?? "Untitled"}
        targetLang={track?.lang ?? "und"}
        textLang={textLang}
        spokenLang={props.spokenLang}
        onSpokenLang={props.onSpokenLang}
        helpLang={helpLang}
        stats={stats}
        comprehension={props.comprehension ?? stats.comprehension}
        tracks={withCues.length ? withCues : snapshot.tracks}
        targetId={track?.id ?? null}
        translationId={translationId}
        settings={settings}
        onTarget={setTargetPick}
        onTranslation={setTranslationId}
        onSettings={updateSettings}
        onThisIsTheVideo={props.onThisIsTheVideo}
        onStartWhisper={props.onStartWhisper}
        onStartOcr={props.onStartOcr}
        onFile={onFile}
      />
      {missingLang && (
        <div className="lla-notice" role="status" data-testid="no-subs-in-lang">
          No {langLabel(missingLang, helpLang)} subtitles in this video.
          {requester && media?.mediaId && <GenerateMissing request={requester} mediaId={media.mediaId} lang={missingLang}
            script={missingLang === "zh" ? zhScript : undefined} tracks={withCues} helpLang={helpLang} />}
        </div>
      )}
      {otherScript && (
        <div className="lla-notice" role="status" data-testid="other-zh-script">
          No {zhScript === "traditional" ? "Traditional" : "Simplified"} Chinese subtitles; showing {zhScript === "traditional" ? "Simplified" : "Traditional"}.
          {requester && media?.mediaId && <GenerateMissing request={requester} mediaId={media.mediaId} lang="zh"
            script={zhScript} tracks={withCues} helpLang={helpLang} />}
        </div>
      )}
      <Tabs tabs={tabItems} value={tab?.id ?? ""} onChange={setTabId} label="Panel tabs" idPrefix="lla" />
      <div className="lla-body" role="tabpanel" id={`lla-panel-${tab?.id}`} aria-labelledby={`lla-tab-${tab?.id}`}>
        {Active && <Active ctx={ctx} />}
        <LookupDrawer data={lookup} ctx={ctx} currentState={lookupState} onSetState={setWord} onClose={closeDrawers} />
        <ExplainDrawer data={explainData} onClose={closeDrawers} />
      </div>
      {status && <div className="lla-status" role="status" onClick={() => setStatus(null)}>{status}</div>}
      <ControlsBar
        playing={playing}
        rate={rate}
        autoPause={settings.autoPause}
        offsetMs={snapshot.offsetMs}
        track={track}
        onPrev={prev}
        onNext={next}
        onPlayPause={playPause}
        onAutoPause={() => updateSettings({ autoPause: !settings.autoPause })}
        loop={!!settings.loop}
        onLoop={() => updateSettings({ loop: !settings.loop })}
        onRate={(r) => controls.setRate(r)}
        onOffset={setOffset}
      />
    </ThemeProvider>
  );
}
