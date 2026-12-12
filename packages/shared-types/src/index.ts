// Generated contract types (from contracts/schema/*.json) + hand-written conveniences.
export * from "./generated/index.js";

import type { WsClientEvent, WsServerEvent } from "./generated/index.js";

/** Bump on every contract change (PRODUCTION_PLAN working rule 2). Must match contracts/schema/version.json. */
export const CONTRACT_VERSION = 2 as const;

/** Any WebSocket event, in either direction. */
export type WsEvent = WsClientEvent | WsServerEvent;
export type WsClientEventType = WsClientEvent["type"];
export type WsServerEventType = WsServerEvent["type"];

/** Narrow a WebSocket event union by its `type`. */
export type WsEventOf<T extends WsEvent["type"]> = Extract<WsEvent, { type: T }>;

/** Base path of the REST API. */
export const API_BASE_PATH = "/api/v1" as const;
