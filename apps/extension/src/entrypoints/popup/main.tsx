/** Toolbar popup entry: engine status and pairing. */
import { createRoot } from "react-dom/client";
import { PairingUi } from "../../ui/PairingUi.js";

createRoot(document.getElementById("root")!).render(<PairingUi compact={true} />);
