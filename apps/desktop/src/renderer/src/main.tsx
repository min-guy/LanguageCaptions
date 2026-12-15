/** Renderer entry: mounts the app inside the engine provider. */
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { EngineProvider } from "./lib/engine";
import { installVolume } from "./lib/volume";
import "./styles.css";

installVolume();
createRoot(document.getElementById("root")!).render(<StrictMode><EngineProvider><App /></EngineProvider></StrictMode>);
