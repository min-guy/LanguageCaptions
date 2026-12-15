/** Desktop app shell: sidebar of auto-discovered screens, engine connection state, first-run setup redirect. */
import { HashRouter, NavLink, Navigate, Route, Routes } from "react-router";
import { Activity } from "./components/Activity";
import { EngineGate } from "./components/EngineGate";
import { NavIcon } from "./components/NavIcon";
import { VolumeControl } from "./components/VolumeControl";
import { screens, type ScreenRoute } from "./lib/routes";
import { SETUP_KEY } from "./screens/setup";

export function App({ routes = screens() }: { routes?: ScreenRoute[] }) {
  const first = routes.find((r) => !r.hidden);
  const home = localStorage.getItem(SETUP_KEY) ? first?.path ?? "/" : "/setup";
  return (
    <HashRouter>
      <div className="shell">
        <nav>
          <div className="brand"><span className="brand-mark">字</span>Language Learning</div>
          {routes.filter((r) => !r.hidden).map((r) => <NavLink key={r.name} to={r.path}><NavIcon name={r.name} />{r.label}</NavLink>)}
          <div className="nav-foot"><Activity /><VolumeControl /></div>
        </nav>
        <main>
          <EngineGate>
            <Routes>
              {routes.map((r) => <Route key={r.name} path={r.path} element={<r.Component />} />)}
              <Route path="*" element={<Navigate to={home} replace />} />
            </Routes>
          </EngineGate>
        </main>
      </div>
    </HashRouter>
  );
}
