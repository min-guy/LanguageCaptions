import { useState, type ReactNode } from "react";
import { useEngine } from "../lib/engine";

/** Renders children once the engine is paired; otherwise shows status, restart and manual pairing. */
export function EngineGate({ children }: { children: ReactNode }) {
  const { info, client, bridge } = useEngine();
  const [code, setCode] = useState("");
  const [err, setErr] = useState<string>();
  if (client) return <>{children}</>;
  return (
    <div className="gate">
      <h2>Engine: {info.status}</h2>
      {info.status === "restarting" && <p>Restarting in {Math.round((info.nextRetryMs ?? 0) / 100) / 10}s (attempt {info.restarts}).</p>}
      {info.error && <p className="error">{info.error}</p>}
      {info.status === "running" && !info.token && (
        <form onSubmit={(e) => { e.preventDefault(); bridge?.pair(code).catch((x: Error) => setErr(x.message)); }}>
          <label>Pairing code <input value={code} onChange={(e) => setCode(e.target.value)} inputMode="numeric" maxLength={6} /></label>
          <button type="submit">Pair</button>
          {err && <p className="error">{err}</p>}
        </form>
      )}
      <button onClick={() => void bridge?.restartEngine()}>Restart engine</button>
      {info.log && info.log.length > 0 && <pre className="log">{info.log.slice(-10).join("\n")}</pre>}
    </div>
  );
}
