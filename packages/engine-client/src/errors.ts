import type { ErrorResponse } from "@lla/shared-types";

/** Non-2xx response from the engine (body is an ErrorResponse when parseable). */
export class EngineError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details?: Record<string, unknown>;
  constructor(status: number, body: Partial<ErrorResponse> | undefined, fallback = "request failed") {
    super(body?.message ?? fallback);
    this.name = "EngineError";
    this.status = status;
    this.code = body?.code ?? `http_${status}`;
    if (body?.details) this.details = body.details;
  }
}

/** The engine could not be reached at all (connection refused, DNS, aborted by network). */
export class EngineUnreachableError extends Error {
  constructor(message: string, override readonly cause?: unknown) { super(message); this.name = "EngineUnreachableError"; }
}
