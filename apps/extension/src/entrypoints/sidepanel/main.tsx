/** Side panel entry: mounts the panel app bound to the active (or popped-out) tab. */
import { createRoot } from "react-dom/client";
import "../../sidepanel/host.css";
import { App } from "../../sidepanel/App.js";

createRoot(document.getElementById("root")!).render(<App />);
