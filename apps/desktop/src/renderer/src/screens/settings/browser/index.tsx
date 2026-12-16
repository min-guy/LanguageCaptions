/** Settings → Browser: connect the browser extension (native host registration, or the pairing code by hand). */
import { BrowserConnection } from "../../../components/BrowserConnection";

export const section = { id: "browser", label: "Browser", order: 6.3 };

export default function BrowserSection() {
  return <section aria-label="Browser connection"><h2>Browser extension</h2><BrowserConnection /></section>;
}
