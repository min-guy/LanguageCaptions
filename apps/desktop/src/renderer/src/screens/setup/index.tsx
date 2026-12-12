/** First-run setup wizard: hardware → models → downloads → dictionaries → finish. */
import { useNavigate } from "react-router";
import { Wizard } from "../../components/Wizard";

export const route = { label: "Setup", order: 90, hidden: true };
export const SETUP_KEY = "lla.setupDone";

export default function Setup() {
  const nav = useNavigate();
  return <div><h1>Setup</h1><Wizard onDone={() => { localStorage.setItem(SETUP_KEY, "1"); nav("/library"); }} /></div>;
}
