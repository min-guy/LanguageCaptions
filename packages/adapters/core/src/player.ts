import type { SubtitleTrack } from "@lla/shared-types";

/** Implemented by each host (A3.3). */
export interface PlayerControls {
  seek(timeSec: number): void;
  play(): void;
  pause(): void;
  setRate(rate: number): void;
}

/** Runs in the frame that contains the <video> (A6.4). */
export interface PlayerAdapter {
  id: string;
  detect(doc: Document): HTMLVideoElement | null;
  tracks(): Promise<SubtitleTrack[]>;
  hideNativeSubtitles(): void;
  controls: PlayerControls;
  interceptFullscreen?(onRequest: () => void): void;
}

/** Records every call; useful in tests and as a no-op host. */
export class EchoPlayerControls implements PlayerControls {
  readonly calls: Array<{ method: "seek" | "play" | "pause" | "setRate"; args: number[] }> = [];
  seek(timeSec: number): void {
    this.calls.push({ method: "seek", args: [timeSec] });
  }
  play(): void {
    this.calls.push({ method: "play", args: [] });
  }
  pause(): void {
    this.calls.push({ method: "pause", args: [] });
  }
  setRate(rate: number): void {
    this.calls.push({ method: "setRate", args: [rate] });
  }
}

/** Controls backed by an HTMLVideoElement. */
export class VideoElementControls implements PlayerControls {
  constructor(private readonly getVideo: () => HTMLVideoElement | null) {}
  seek(timeSec: number): void {
    const v = this.getVideo();
    if (v) v.currentTime = timeSec;
  }
  play(): void {
    void this.getVideo()?.play();
  }
  pause(): void {
    this.getVideo()?.pause();
  }
  setRate(rate: number): void {
    const v = this.getVideo();
    if (v) v.playbackRate = rate;
  }
}

/** Base class: subclasses provide `id`, `detect`, and optionally `tracks`. */
export abstract class BasePlayerAdapter implements PlayerAdapter {
  abstract readonly id: string;
  controls: PlayerControls;
  protected video: HTMLVideoElement | null = null;

  constructor(controls?: PlayerControls) {
    this.controls = controls ?? new VideoElementControls(() => this.video);
  }

  abstract detect(doc: Document): HTMLVideoElement | null;

  async tracks(): Promise<SubtitleTrack[]> {
    return [];
  }

  hideNativeSubtitles(): void {}
}

/** Generic adapter: first <video> in the document. */
export class Html5EchoPlayerAdapter extends BasePlayerAdapter {
  readonly id = "html5";
  hidden = false;

  detect(doc: Document): HTMLVideoElement | null {
    this.video = doc.querySelector("video");
    return this.video;
  }

  override hideNativeSubtitles(): void {
    this.hidden = true;
    this.video?.querySelectorAll("track").forEach((t) => t.setAttribute("default", "false"));
  }
}
