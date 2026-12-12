import { browser } from "wxt/browser";
import type { KeyValueArea } from "./storage.js";

/** Real chrome.storage.local as a KeyValueArea. */
export const localArea = (): KeyValueArea => browser.storage.local as unknown as KeyValueArea;
