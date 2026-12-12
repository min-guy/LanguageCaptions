import { useEngine } from "../../lib/engine";
import { ReviewView } from "./ReviewView";

export const route = { label: "Review", order: 3 };

export default function Review() {
  const { client } = useEngine();
  return client ? <ReviewView client={client} /> : <p>Connecting to the engine...</p>;
}
