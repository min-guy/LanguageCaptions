/** Options page entry: engine pairing and extension settings. */
import { createRoot } from "react-dom/client";
import { PairingUi } from "../../ui/PairingUi.js";

createRoot(document.getElementById("root")!).render(<PairingUi compact={false} />);
