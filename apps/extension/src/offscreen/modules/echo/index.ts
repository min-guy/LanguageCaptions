import { EchoOffscreenModule } from "@lla/adapters-core";

/** Smoke-test module: echoes every message back. Real modules (ringbuffer, pcm-stream, clip...) live next to it. */
export default new EchoOffscreenModule();
