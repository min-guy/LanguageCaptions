import type { MediaRef } from "@lla/shared-types";

/** CSS selectors for the player container / iframe (A6.4 `studyLayout`). */
export interface LayoutSpec {
  /** Selector of the element that contains the player. */
  playerContainer: string;
  /** Selector of an iframe holding the player, if any. */
  playerIframe?: string;
  /** Selectors of elements to hide in study mode. */
  hide?: string[];
}

/** Runs in the top frame; optional, for known sites (A6.4). */
export interface SiteAdapter {
  matches(url: URL): boolean;
  media(): Partial<MediaRef>;
  studyLayout?(): LayoutSpec;
  preferredPlayer?: string;
}

export abstract class BaseSiteAdapter implements SiteAdapter {
  preferredPlayer?: string;
  abstract matches(url: URL): boolean;
  media(): Partial<MediaRef> {
    return {};
  }
}

/** Matches a fixed hostname; for tests. */
export class EchoSiteAdapter extends BaseSiteAdapter {
  constructor(
    readonly host = "example.test",
    private readonly mediaInfo: Partial<MediaRef> = {},
    private readonly layout: LayoutSpec = { playerContainer: "#player" },
  ) {
    super();
  }
  matches(url: URL): boolean {
    return url.hostname === this.host;
  }
  override media(): Partial<MediaRef> {
    return this.mediaInfo;
  }
  studyLayout(): LayoutSpec {
    return this.layout;
  }
}
