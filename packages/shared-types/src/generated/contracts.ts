/* eslint-disable */
/**
 * GENERATED FILE - DO NOT EDIT.
 * Source: contracts/schema/*.json. Regenerate with `pnpm codegen`.
 */

/**
 * Availability status (A4.4).
 */
export type AvailabilityStatus = "recommended" | "full_gpu" | "slower" | "unavailable";
/**
 * Card template.
 */
export type CardTemplate = "sentence" | "listening" | "word" | "cloze";
/**
 * Where media comes from.
 */
export type MediaSource = "local" | "youtube" | "youtube_saved" | "site" | "generic";
/**
 * User's state for a word.
 */
export type WordState = "unknown" | "learning" | "known" | "ignored";
/**
 * Language code.
 */
export type Lang = "ja" | "ko" | "zh" | "vi" | "de" | "ru" | "en";
/**
 * Hardware profile tier (A4.2).
 */
export type HardwareProfileName = "cpu_only" | "low" | "mid" | "high" | "ultra";
/**
 * Job status.
 */
export type JobStatus = "queued" | "waiting_network" | "running" | "done" | "failed" | "cancelled";
/**
 * Step of the lookup resolution chain.
 */
export type LookupSource = "dict" | "wiktionary" | "pivot_llm" | "llm" | "compound";
/**
 * Origin kind of a subtitle track.
 */
export type SubtitleKind = "human" | "auto" | "whisper" | "mt" | "user_file" | "ocr";
/**
 * Model backend.
 */
export type ModelBackendName = "faster_whisper" | "ctranslate2" | "llamacpp" | "rapidocr" | "none";
/**
 * Model registry kind.
 */
export type ModelKind = "asr" | "mt" | "llm" | "ocr" | "asset";
/**
 * FSRS rating.
 */
export type ReviewRating = "again" | "hard" | "good" | "easy";
/**
 * Raw subtitle format.
 */
export type SubtitleFormat = "srt" | "vtt" | "ass" | "ssa" | "ttml" | "json3" | "srv3" | "lrc" | "sbv" | "other";
/**
 * Client to engine WebSocket events, discriminated by type.
 */
export type WsClientEvent = WsSessionPlayback | WsSessionAttach | WsAudioPcm | WsOcrFrame | WsIngestSegment | WsPing;
/**
 * Engine to client WebSocket events, discriminated by type.
 */
export type WsServerEvent =
  WsSessionTracks | WsSessionCueUpdate | WsVocabChanged | WsJobProgress | WsModelsChanged | WsOfflineChanged | WsError;
/**
 * Contract version. Bump on any contract change (PRODUCTION_PLAN working rule 2).
 */
export type ContractVersion = 3;

/**
 * POST /assets/download-all response.
 */
export interface AssetsDownloadAllResponse {
  jobIds: string[];
  totalSizeGb?: number;
}
/**
 * POST /sessions/{id}/autosync body.
 */
export interface AutosyncRequest {
  trackId: string;
  method: "captured_audio" | "whisper";
}
/**
 * POST /sessions/{id}/autosync response.
 */
export interface AutosyncResponse {
  trackId: string;
  offsetMs?: number;
  confidence?: number;
  jobId?: string;
}
/**
 * A study card.
 */
export interface Card {
  id: string;
  template: CardTemplate;
  lemmaId?: number;
  sentence: string;
  translation?: string;
  audioPath?: string;
  imagePath?: string;
  media: MediaRef;
  startMs: number;
  endMs: number;
  /**
   * The card's word or phrase (word and cloze cards).
   */
  lemma?: string;
  reading?: string;
  /**
   * Language of the sentence (from the word or the video).
   */
  lang?: string;
  /**
   * The sentence's words with readings and the user's word states (for readings above words and the cloze gap).
   */
  tokens?: Token[];
  /**
   * Short dictionary meaning of the card's word in the help language.
   */
  gloss?: string;
  /**
   * Grammar patterns the sentence uses (8F).
   */
  grammar?: {
    id: string;
    name: string;
    meaning: string;
  }[];
}
/**
 * Reference to a media item.
 */
export interface MediaRef {
  mediaId: string;
  source: MediaSource;
  site?: string;
  title?: string;
  episode?: string;
  url?: string;
  durationMs?: number;
}
/**
 * A token of a cue. start/end are character offsets into Cue.text.
 */
export interface Token {
  surface: string;
  lemma: string;
  lemmaId?: number;
  reading?: string;
  pos: string;
  start: number;
  end: number;
  isWord: boolean;
  state?: WordState;
  inflection?: string;
}
/**
 * Comprehension score for a media item.
 */
export interface Comprehension {
  score: number;
  knownTokens?: number;
  totalTokens?: number;
  unknownLemmas?: number;
  computedAt?: string;
}
/**
 * POST /cards body. Audio/image as base64, or paths for local media.
 */
export interface CreateCardRequest {
  template: CardTemplate;
  lemmaId?: number;
  sentence: string;
  translation?: string;
  notes?: string;
  media: MediaRef;
  startMs: number;
  endMs: number;
  audioBase64?: string;
  audioMime?: string;
  imageBase64?: string;
  imageMime?: string;
  audioPath?: string;
  imagePath?: string;
}
/**
 * POST /cards response.
 */
export interface CreateCardResponse {
  card: Card;
}
/**
 * POST /sessions body.
 */
export interface CreateSessionRequest {
  media: MediaRef;
  helpLang?: Lang;
}
/**
 * POST /sessions response.
 */
export interface CreateSessionResponse {
  sessionId: string;
  mediaId: string;
}
/**
 * A subtitle cue.
 */
export interface Cue {
  id: string;
  startMs: number;
  endMs: number;
  text: string;
  tokens?: Token[];
  translation?: string;
  words?: WordTiming[];
}
/**
 * Per-word timing inside a cue (token index i).
 */
export interface WordTiming {
  startMs: number;
  endMs: number;
  i: number;
}
/**
 * Dictionary entry.
 */
export interface DictEntry {
  lemma: string;
  reading?: string;
  pos?: string;
  freqRank?: number;
  senses: DictSense[];
  /**
   * Japanese pitch accent: downstep positions in morae (0 = heiban, 1 = atamadaka, …); several when the word has more than one accepted accent.
   */
  pitch?: number[];
}
/**
 * One dictionary sense.
 */
export interface DictSense {
  gloss: string;
  glossLang: Lang;
  source: string;
}
/**
 * POST /downloads body.
 */
export interface DownloadRequest {
  strategy: "url" | "captured" | "ingest";
  pageUrl?: string;
  streamUrl?: string;
  headers?: {
    [k: string]: string;
  };
  quality?: string;
  mediaId?: string;
  /**
   * The page's title (names the saved file).
   */
  title?: string;
  /**
   * Subtitle files the page lists besides the stream (<track> elements, player data, files the player loaded); the engine saves those in the languages you study or read.
   *
   * @maxItems 80
   */
  subtitles?: {
    url: string;
    lang?: string;
    label?: string;
    format?: "vtt" | "srt" | "ass";
  }[];
}
/**
 * POST /downloads response.
 */
export interface DownloadResponse {
  jobId: string;
  mediaId?: string;
}
/**
 * Error body for non-2xx responses.
 */
export interface ErrorResponse {
  code: string;
  message: string;
  details?: {
    [k: string]: unknown;
  };
}
/**
 * One chunk of the streamed /explain response (newline-delimited JSON or SSE data).
 */
export interface ExplainChunk {
  text: string;
  done: boolean;
  model?: string;
}
/**
 * POST /explain body.
 */
export interface ExplainRequest {
  lang: Lang;
  cueText: string;
  helpLang: Lang;
  mode: "explain" | "ask";
  question?: string;
  sessionId?: string;
}
/**
 * A program the engine runs but does not ship as a Python package (ffmpeg, llama-server, Java).
 */
export interface ExternalTool {
  id: "ffmpeg" | "llama-server" | "java";
  label: string;
  /**
   * Which features need it, in plain words.
   */
  neededFor: string;
  /**
   * true: the app does not work without it; false: optional extra.
   */
  required: boolean;
  found: boolean;
  path?: string;
  version?: string;
  /**
   * Shipped with the installed app (not installed by the user).
   */
  bundled: boolean;
  /**
   * How to install it on this OS, when missing.
   */
  installHint?: string;
}
/**
 * GET /tools response.
 */
export interface ExternalToolsResponse {
  tools: ExternalTool[];
}
/**
 * GPU details.
 */
export interface GpuInfo {
  vendor?: string;
  name: string;
  vramTotalGb: number;
  vramFreeGb?: number;
  driver?: string;
  cudaUsable: boolean;
  computeCapability?: string;
}
/**
 * GET /hardware response; saved per device (A4.1).
 */
export interface HardwareProfile {
  machineId: string;
  os?: string;
  gpu: GpuInfo | null;
  ramTotalGb: number;
  ramAvailableGb?: number;
  ramBudgetGb: number;
  cpuCores: number;
  avx2?: boolean;
  avx512?: boolean;
  diskFreeGb: number;
  profile: HardwareProfileName;
  benchmark?: {
    whisperSmallSec?: number;
    llmTokensPerSec?: number;
  };
  detectedAt?: string;
}
/**
 * GET /health response.
 */
export interface HealthResponse {
  status: "ok" | "starting" | "degraded";
  engineVersion: string;
  contractVersion: number;
  offlineMode?: boolean;
  uptimeSec?: number;
}
/**
 * POST /media/import body (local path or URL via yt-dlp).
 */
export interface ImportMediaRequest {
  path?: string;
  url?: string;
  lang?: Lang;
  title?: string;
}
/**
 * POST /media/import response.
 */
export interface ImportMediaResponse {
  mediaId: string;
  jobId?: string;
}
/**
 * A persistent job.
 */
export interface Job {
  id: string;
  kind: string;
  mediaId?: string;
  status: JobStatus;
  progress: number;
  message?: string;
  error?: string;
  payload?: {
    [k: string]: unknown;
  };
  createdAt?: string;
  updatedAt?: string;
  result?: {
    [k: string]: unknown;
  };
}
/**
 * Reference to a created job.
 */
export interface JobRef {
  jobId: string;
}
/**
 * GET /jobs response.
 */
export interface JobsResponse {
  jobs: Job[];
}
/**
 * An example sentence the word was seen in.
 */
export interface LookupExample {
  cueText: string;
  mediaTitle: string;
  mediaId: string;
  startMs: number;
}
/**
 * POST /lookup body.
 */
export interface LookupRequest {
  lang: Lang;
  cueText: string;
  tokenIndex: number;
  helpLang: Lang;
  sessionId?: string;
}
/**
 * Result of a word lookup.
 */
export interface LookupResult {
  token: Token;
  entries: DictEntry[];
  sourceChain: LookupSource[];
  seenCount: number;
  examples: LookupExample[];
}
/**
 * GET /media/{id} response.
 */
export interface MediaDetail {
  media: MediaRef;
  lang?: Lang;
  addedAt?: string;
  lastPositionMs?: number;
  localPath?: string;
  subOffsetMs?: number;
  tracks: SubtitleTrack[];
  comprehension?: Comprehension;
  aliases?: string[];
}
/**
 * A subtitle track; cues may be omitted in listings.
 */
export interface SubtitleTrack {
  id: string;
  lang: Lang | "und";
  kind: SubtitleKind;
  label?: string;
  cues?: Cue[];
}
/**
 * POST /media/{id}/link body.
 */
export interface MediaLinkRequest {
  otherMediaId: string;
  relation?: "mirror" | "offline_copy";
}
/**
 * POST /media/{id}/link response.
 */
export interface MediaLinkResponse {
  mediaId: string;
  linkedMediaId: string;
}
/**
 * GET /media response.
 */
export interface MediaListResponse {
  items: MediaSummary[];
  total: number;
}
/**
 * Library entry.
 */
export interface MediaSummary {
  media: MediaRef;
  lang?: Lang;
  addedAt: string;
  lastPositionMs?: number;
  localPath?: string;
  comprehension?: Comprehension;
}
/**
 * Result of ModelBackend.estimate (A4.4).
 */
export interface ModelAvailability {
  status: AvailabilityStatus;
  recommended: boolean;
  reason?: string;
  estimatedTps?: number;
  placement?: "gpu" | "cpu_offload" | "cpu" | "none";
}
/**
 * Downloadable file of a model.
 */
export interface ModelFile {
  url: string;
  sha256?: string;
  sizeGb: number;
}
/**
 * Registry entry plus availability and install state.
 */
export interface ModelInfo {
  entry: ModelRegistryEntry;
  availability: ModelAvailability;
  installed: boolean;
  selected: boolean;
  downloadJobId?: string;
}
/**
 * One entry of engine/app/ai/registry.yaml (A4.3).
 */
export interface ModelRegistryEntry {
  id: string;
  kind: ModelKind;
  backend: ModelBackendName;
  file?: ModelFile;
  langs: Lang[];
  requires: ModelRequires;
  quality: number;
  speedHint?: ModelSpeedHint;
  label?: string;
}
/**
 * Resource needs of a model (A4.3).
 */
export interface ModelRequires {
  weightsGb: number;
  kvGbPer4kCtx?: number;
  minVramGbFullGpu?: number;
  cpuOffload?: boolean;
  needsCuda?: boolean;
}
/**
 * Speed hints in tokens/s (or realtime factor for asr).
 */
export interface ModelSpeedHint {
  fullGpuTps?: number;
  offloadTps?: number;
}
/**
 * POST /models/{id}/select body.
 */
export interface ModelSelectRequest {
  role?: "asr" | "mt" | "llm" | "ocr";
}
/**
 * POST /models/{id}/select response.
 */
export interface ModelSelectResponse {
  selected: {
    [k: string]: string;
  };
}
/**
 * GET /models response.
 */
export interface ModelsResponse {
  models: ModelInfo[];
  hardware: HardwareProfile;
}
/**
 * Installed state of an asset.
 */
export interface OfflineAsset {
  id: string;
  kind: ModelKind;
  installed: boolean;
  sizeGb?: number;
}
/**
 * Whether a feature works offline right now.
 */
export interface OfflineFeature {
  feature: string;
  available: boolean;
  missingAssets?: string[];
}
/**
 * GET /offline/status response.
 */
export interface OfflineStatus {
  offlineMode: boolean;
  assets: OfflineAsset[];
  features: OfflineFeature[];
  fullyOffline?: boolean;
}
/**
 * POST /pair body.
 */
export interface PairRequest {
  code: string;
  clientName?: string;
  clientKind?: "extension" | "desktop" | "other";
}
/**
 * POST /pair response.
 */
export interface PairResponse {
  token: string;
  contractVersion: number;
  engineVersion: string;
}
/**
 * Playback position of a session.
 */
export interface PlaybackState {
  sessionId: string;
  timeMs: number;
  rate: number;
  paused: boolean;
}
/**
 * POST /review/{cardId} body.
 */
export interface ReviewAnswerRequest {
  rating: ReviewRating;
  durationMs?: number;
}
/**
 * POST /review/{cardId} response.
 */
export interface ReviewAnswerResponse {
  cardId: string;
  nextDueAt: string;
  next?: Card | null;
}
/**
 * GET /review/next response; card is null when nothing is due.
 */
export interface ReviewNextResponse {
  card: Card | null;
  dueCount: number;
  newCount?: number;
}
/**
 * GET/PUT /settings. User prefs (portable) plus device profile (per device).
 */
export interface Settings {
  helpLang?: Lang;
  targetLangs?: Lang[];
  offlineMode?: boolean;
  user?: {
    [k: string]: unknown;
  };
  device?: {
    selectedModels?: {
      [k: string]: string;
    };
    modelsDir?: string;
    mediaDir?: string;
    [k: string]: unknown;
  };
}
/**
 * Daily aggregate.
 */
export interface StatsDay {
  date: string;
  watchedMs: number;
  lookups: number;
  reviews: number;
  newWords: number;
}
/**
 * GET /stats response.
 */
export interface StatsResponse {
  days: StatsDay[];
  totals: {
    knownWords?: number;
    learningWords?: number;
    cards?: number;
    watchedMs?: number;
    reviewStreakDays?: number;
  };
}
/**
 * Time range in ms.
 */
export interface TimeRange {
  startMs: number;
  endMs: number;
}
/**
 * POST /sessions/{id}/tracks body.
 */
export interface UploadTrackRequest {
  format: SubtitleFormat;
  lang?: Lang;
  kind: SubtitleKind;
  body: string;
  label?: string;
}
/**
 * POST /sessions/{id}/tracks response.
 */
export interface UploadTrackResponse {
  trackId: string;
  jobId?: string;
}
/**
 * Vocabulary row.
 */
export interface VocabItem {
  lemmaId: number;
  lang: Lang;
  lemma: string;
  reading?: string;
  pos?: string;
  state: WordState;
  seenCount: number;
  lookupCount?: number;
  firstSeenAt?: string;
  updatedAt?: string;
  /**
   * Rank in the language's frequency list (1 = most common); absent when the word is not in it.
   */
  freqRank?: number;
}
/**
 * GET /vocab query parameters.
 */
export interface VocabQuery {
  lang?: Lang;
  state?: WordState;
  q?: string;
  sort?: "seen" | "recent" | "alpha" | "freq";
  limit?: number;
  offset?: number;
}
/**
 * GET /vocab response.
 */
export interface VocabResponse {
  items: VocabItem[];
  total: number;
}
/**
 * PUT /words/{lemmaId} body.
 */
export interface WordStateRequest {
  state: WordState;
}
/**
 * PUT /words/{lemmaId} response.
 */
export interface WordStateResponse {
  lemmaId: number;
  state: WordState;
  updatedAt: string;
}
/**
 * Metadata envelope for a 16 kHz mono PCM chunk. Bytes follow as a binary frame (or in dataBase64 if the transport cannot send binary).
 */
export interface WsAudioPcm {
  type: "audio.pcm";
  payload: AudioPcmPayload;
}
export interface AudioPcmPayload {
  sessionId: string;
  seq: number;
  timestampMs: number;
  sampleRate: 16000;
  channels: 1;
  format: "s16le";
  byteLength?: number;
  dataBase64?: string;
}
/**
 * Playback state, ~4 Hz.
 */
export interface WsSessionPlayback {
  type: "session.playback";
  payload: PlaybackState;
}
/**
 * Attach a client to a session.
 */
export interface WsSessionAttach {
  type: "session.attach";
  payload: SessionAttachPayload;
}
export interface SessionAttachPayload {
  sessionId: string;
  clientKind?: "extension" | "desktop" | "other";
  host?: "chrome" | "inpage" | "desktop";
}
/**
 * Metadata envelope for a cropped subtitle-region frame. Bytes follow as a binary frame (or in dataBase64).
 */
export interface WsOcrFrame {
  type: "ocr.frame";
  payload: OcrFramePayload;
}
export interface OcrFramePayload {
  sessionId: string;
  seq: number;
  timestampMs: number;
  mime: "image/jpeg" | "image/webp";
  width?: number;
  height?: number;
  byteLength?: number;
  dataBase64?: string;
}
/**
 * Metadata envelope for a downloaded stream segment (download strategy 3). Bytes follow as a binary frame.
 */
export interface WsIngestSegment {
  type: "ingest.segment";
  payload: IngestSegmentPayload;
}
export interface IngestSegmentPayload {
  jobId: string;
  seq: number;
  kind: "video" | "audio" | "init" | "muxed";
  mime?: string;
  byteLength: number;
  last?: boolean;
  dataBase64?: string;
}
/**
 * Keepalive ping (no payload).
 */
export interface WsPing {
  type: "ping";
}
/**
 * Error report for a client event.
 */
export interface WsError {
  type: "error";
  payload: WsErrorPayload;
}
export interface WsErrorPayload {
  code: string;
  message: string;
}
/**
 * Job progress update.
 */
export interface WsJobProgress {
  type: "job.progress";
  payload: Job;
}
/**
 * Model install/selection/availability changed.
 */
export interface WsModelsChanged {
  type: "models.changed";
  payload: ModelsChangedPayload;
}
export interface ModelsChangedPayload {
  modelIds?: string[];
  reason?: "download" | "select" | "hardware" | "availability";
}
/**
 * Offline status changed.
 */
export interface WsOfflineChanged {
  type: "offline.changed";
  payload: OfflineStatus;
}
/**
 * Processed tracks with tokens/translations.
 */
export interface WsSessionTracks {
  type: "session.tracks";
  payload: SessionTracksPayload;
}
export interface SessionTracksPayload {
  sessionId: string;
  tracks: SubtitleTrack[];
}
/**
 * Late translations and live ASR lines.
 */
export interface WsSessionCueUpdate {
  type: "session.cueUpdate";
  payload: SessionCueUpdatePayload;
}
export interface SessionCueUpdatePayload {
  sessionId: string;
  trackId: string;
  cues: Cue[];
  live?: boolean;
}
/**
 * Vocabulary changed.
 */
export interface WsVocabChanged {
  type: "vocab.changed";
  payload: VocabChangedPayload;
}
export interface VocabChangedPayload {
  lemmaIds: number[];
  states?: {
    [k: string]: WordState;
  };
}
