import { EngineClient } from "@lla/engine-client";
import type { Job } from "@lla/shared-types";
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import type { EngineInfo, LlaBridge } from "../../../shared/ipc";

interface Ctx { info: EngineInfo; client: EngineClient | null; bridge: LlaBridge | undefined }
const EngineCtx = createContext<Ctx | null>(null);

const EMPTY: EngineInfo = { mode: "real", status: "starting", restarts: 0 };

/** Tracks engine status via the preload bridge and builds an EngineClient once base URL + token are known. */
export function EngineProvider({ children, client: injected, info: injectedInfo, bridge = window.lla }: { children: ReactNode; client?: EngineClient; info?: EngineInfo; bridge?: LlaBridge | undefined }) {
  const [info, setInfo] = useState<EngineInfo>(injectedInfo ?? EMPTY);
  useEffect(() => {
    if (injectedInfo || !bridge) return;
    let live = true;
    void bridge.getEngineInfo().then((i) => live && setInfo(i));
    const off = bridge.onEngineInfo((i) => setInfo(i));
    return () => { live = false; off(); };
  }, [bridge, injectedInfo]);

  const client = useMemo(() => injected ?? (info.baseUrl && info.token ? new EngineClient({ baseUrl: info.baseUrl, token: info.token }) : null), [injected, info.baseUrl, info.token]);
  useEffect(() => {
    if (!client || injected) return;
    client.connect();
    return () => client.close();
  }, [client, injected]);
  return <EngineCtx.Provider value={{ info, client, bridge }}>{children}</EngineCtx.Provider>;
}

export function useEngine(): Ctx {
  const c = useContext(EngineCtx);
  if (!c) throw new Error("EngineProvider missing");
  return c;
}

/** Live job map from `job.progress` events (plus the initial GET /jobs). */
export function useJobs(client: EngineClient | null): Record<string, Job> {
  const [jobs, setJobs] = useState<Record<string, Job>>({});
  useEffect(() => {
    if (!client) return;
    let live = true;
    const off = client.on("job.progress", (j) => setJobs((p) => ({ ...p, [j.id]: j })));
    void client.jobs().then((r) => live && setJobs((p) => ({ ...Object.fromEntries(r.jobs.map((j) => [j.id, j])), ...p }))).catch(() => undefined);
    return () => { live = false; off(); };
  }, [client]);
  return jobs;
}

/** Load something from the engine; reload() refetches. */
export function useLoad<T>(fn: ((c: EngineClient) => Promise<T>) | null, deps: unknown[] = []): { data: T | undefined; error: string | undefined; reload: () => void } {
  const { client } = useEngine();
  const [data, setData] = useState<T>();
  const [error, setError] = useState<string>();
  const [n, setN] = useState(0);
  useEffect(() => {
    if (!client || !fn) return;
    let live = true;
    fn(client).then((d) => { if (live) { setData(d); setError(undefined); } }, (e: Error) => live && setError(e.message));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [client, n, ...deps]);
  return { data, error, reload: () => setN((x) => x + 1) };
}
