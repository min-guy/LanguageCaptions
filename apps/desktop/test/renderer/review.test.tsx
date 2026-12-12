import type { Card, ReviewAnswerRequest } from "@lla/shared-types";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { describe, expect, it } from "vitest";
import { ReviewView, type ReviewClient } from "../../src/renderer/src/screens/review/ReviewView";

const mk = (i: number): Card => ({
  id: `c${i}`, template: i % 2 ? "listening" : "sentence", sentence: `Satz ${i}`, translation: `Sentence ${i}`,
  audioPath: `/api/v1/cards/c${i}/audio`, media: { mediaId: "m1", source: "local" }, startMs: 5000 + i, endMs: 7000,
});

function fake(n: number) {
  const queue = Array.from({ length: n }, (_, i) => mk(i));
  const answered: { id: string; rating: string }[] = [];
  const client: ReviewClient = {
    baseUrl: "http://x", token: "tok",
    reviewNext: async () => ({ card: queue[0] ?? null, dueCount: 0, newCount: queue.length }),
    answerReview: async (id: string, b: ReviewAnswerRequest) => { answered.push({ id, rating: b.rating }); queue.shift(); return { cardId: id, nextDueAt: "x", next: queue[0] ?? null }; },
  };
  const urls: { url: string; auth: string }[] = [];
  const fetchImpl = (async (url: string, init?: RequestInit) => {
    urls.push({ url, auth: (init?.headers as Record<string, string>)?.Authorization ?? "" });
    if (url.endsWith("/review/progress")) return new Response(JSON.stringify({ languages: [{ lang: "de", newDone: answered.length, reviewsDone: 0, newLimit: 20, reviewsLimit: 200, dueRemaining: 0, newRemaining: queue.length }] }), { status: 200 });
    return new Response(new Blob(["x"]), { status: 200 });
  }) as unknown as typeof fetch;
  return { client, answered, urls, fetchImpl };
}

function Where() { const l = useLocation(); return <p data-testid="where">{l.pathname + l.search}</p>; }
const view = (f: ReturnType<typeof fake>) => render(
  <MemoryRouter initialEntries={["/review"]}>
    <Routes><Route path="/review" element={<ReviewView client={f.client} fetchImpl={f.fetchImpl} />} /><Route path="/player" element={<Where />} /></Routes>
  </MemoryRouter>);

describe("review screen", () => {
  it("runs a 50-card session with keyboard ratings 1-4 and shows daily progress", async () => {
    const f = fake(50); const user = userEvent.setup(); view(f);
    for (let i = 0; i < 50; i++) {
      await waitFor(() => expect(screen.getByTestId("card")).toBeInTheDocument());
      await user.keyboard(" ");
      await screen.findByTestId("translation");
      await user.keyboard(String((i % 4) + 1));
      await waitFor(() => expect(f.answered.length).toBe(i + 1));
    }
    expect(f.answered.map((a) => a.rating).slice(0, 4)).toEqual(["again", "hard", "good", "easy"]);
    expect(await screen.findByTestId("empty")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByTestId("progress-de")).toHaveTextContent("new 50/20"));
    expect(f.urls.some((u) => u.url.endsWith("/cards/c0/audio") && u.auth === "Bearer tok")).toBe(true);
  });
  it("does not rate before the answer is shown; Watch in context navigates to the player", async () => {
    const f = fake(2); const user = userEvent.setup(); view(f);
    await screen.findByTestId("card");
    await user.keyboard("3");
    expect(f.answered.length).toBe(0);
    await user.keyboard("{Enter}");
    await user.click(await screen.findByRole("button", { name: "Watch in context" }));
    expect((await screen.findByTestId("where")).textContent).toBe("/player?mediaId=m1&startMs=4000");
  });
});
