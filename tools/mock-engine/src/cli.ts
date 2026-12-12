#!/usr/bin/env node
/** `mock-engine` CLI: runs the fake engine for UI development and tests. */
import { startMockEngine } from "./server.js";

function arg(name: string): string | undefined {
  const i = process.argv.indexOf(`--${name}`);
  if (i >= 0) return process.argv[i + 1];
  return process.argv.find((a) => a.startsWith(`--${name}=`))?.split("=")[1];
}
const port = Number(arg("port") ?? process.env.MOCK_ENGINE_PORT ?? process.env.PORT ?? 47100);

const engine = await startMockEngine({ port, host: "127.0.0.1" });
console.log(`[mock-engine] listening on ${engine.url}/api/v1  (pair with any 6-digit code; dev token via MOCK_ENGINE_TOKEN)`);
if (engine.discoveryFile) console.log(`[mock-engine] discovery file: ${engine.discoveryFile}`);
const stop = () => engine.close().finally(() => process.exit(0));
process.on("SIGINT", stop);
process.on("SIGTERM", stop);
