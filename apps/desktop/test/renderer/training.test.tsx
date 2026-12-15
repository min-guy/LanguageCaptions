import type { Card, ReviewAnswerRequest } from "@lla/shared-types";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { GoalBar } from "../../src/renderer/src/components/GoalBar";
import { checkDictation, normalize, suggestRating, type Goal } from "../../src/renderer/src/lib/training";
import { clozeParts, ReviewView, type ReviewClient } from "../../src/renderer/src/screens/review/ReviewView";

describe("dictation checking", () => {
  it("ignores case, punctuation and spaces; marks what was missed", () => {
    expect(normalize("Guten Tag, Anna!")).toBe("gutentaganna");
    const ok = checkDictation("Guten Tag, Anna!", "guten tag anna");
    expect(ok.correct).toBe(true);
    expect(ok.score).toBe(1);
    const r = checkDictation("私は猫が好き。", "私猫が好き");
    expect(r.correct).toBe(false);
    expect(r.parts).toEqual([{ text: "私", ok: true }, { text: "は", ok: false }, { text: "猫が好き。", ok: true }]);
    expect(suggestRating(r)).toBe("hard");
    expect(suggestRating(checkDictation("abc", "x"))).toBe("again");
    expect(checkDictation("abc", "abcxyz").correct).toBe(false); // extra words are not right either
  });
  it("cuts the word out of the sentence for cloze cards", () => {
    expect(clozeParts("今日は猫を見た", "猫")).toEqual(["今日は", "猫", "を見た"]);
    expect(clozeParts("今日は猫を見た", "犬")).toBeNull();
  });
});

const goal: Goal = { target: 30, points: 12, met: false, streakDays: 4, today: { reviews: 6, newWords: 3, cards: 0, minutes: 0, dictation: 0, dictationCorrect: 0 },
  pointsPer: { reviews: 1, newWords: 2, cards: 3, minutes: 1, dictation: 1, dictationCorrect: 1 }, days: [{ date: "2026-12-15", points: 12 }] };

describe("daily goal", () => {
  it("shows points, streak and what earned them; the target can be changed", async () => {
    const set: number[] = [];
    const user = userEvent.setup();
    render(<GoalBar source={{ get: async () => goal, setTarget: async (n) => { set.push(n); return { ...goal, target: n, met: 12 >= n }; } }} />);
    expect(await screen.findByTestId("goal-points")).toHaveTextContent("12 / 30 points");
    expect(screen.getByTestId("goal-streak")).toHaveTextContent("4 day streak");
    expect(screen.getByTestId("goal")).toHaveTextContent("6 reviews (+6) · 3 new words (+6)");
    await user.click(screen.getByRole("button", { name: "30" }));
    const input = screen.getByLabelText("Daily goal");
    await user.clear(input);
    await user.type(input, "10{Enter}");
    expect(set).toEqual([10]);
    expect(await screen.findByLabelText("goal met")).toBeInTheDocument();
  });
});

function reviewWith(card: Card) {
  const answered: string[] = [];
  let next: Card | null = card;
  const client: ReviewClient = {
    baseUrl: "http://x", token: "t",
    reviewNext: async () => ({ card: next, dueCount: 1, newCount: 0 }),
    answerReview: async (id: string, b: ReviewAnswerRequest) => { answered.push(b.rating); next = null; return { cardId: id, nextDueAt: "x", next: null }; },
  };
  const fetchImpl = (async (url: string) => url.endsWith("/goal") ? new Response(JSON.stringify(goal)) : url.endsWith("/progress")
    ? new Response(JSON.stringify({ languages: [] })) : new Response(new Blob(["x"]))) as unknown as typeof fetch;
  render(<MemoryRouter><ReviewView client={client} fetchImpl={fetchImpl} /></MemoryRouter>);
  return answered;
}
const base = { id: "c1", media: { mediaId: "m", source: "local" as const }, startMs: 0, endMs: 1000 };

describe("review cards", () => {
  it("cloze: the word is a gap until the answer is shown", async () => {
    const user = userEvent.setup();
    reviewWith({ ...base, template: "cloze", sentence: "今日は猫を見た", lemma: "猫" });
    const s = await screen.findByTestId("sentence");
    expect(s).toHaveTextContent("今日はを見た");
    await user.keyboard(" ");
    expect(screen.getByTestId("sentence")).toHaveTextContent("今日は猫を見た");
    expect(await screen.findByTestId("goal")).toBeInTheDocument();
  });
  it("word: the word first, reading and sentence after", async () => {
    const user = userEvent.setup();
    reviewWith({ ...base, template: "word", sentence: "猫が好き", lemma: "猫", reading: "ねこ" });
    expect(await screen.findByTestId("word")).toHaveTextContent("猫");
    expect(screen.queryByTestId("sentence")).toBeNull();
    await user.keyboard(" ");
    expect(screen.getByTestId("reading")).toHaveTextContent("ねこ");
    expect(screen.getByTestId("sentence")).toHaveTextContent("猫が好き");
  });
  it("type what you hear: checks the typed line and suggests a rating", async () => {
    localStorage.setItem("lla.review.typeWhatYouHear", "1");
    const user = userEvent.setup();
    const answered = reviewWith({ ...base, template: "listening", sentence: "Guten Tag", audioPath: "/api/v1/cards/c1/audio" });
    const input = await screen.findByTestId("dictation-input");
    expect(screen.queryByTestId("sentence")).toBeNull();
    await user.type(input, "guten tag{Enter}");
    expect(await screen.findByTestId("dictation-result")).toHaveTextContent("Guten Tag — 100% ✓");
    expect(screen.getByRole("button", { name: "3 · Good" })).toHaveClass("suggested");
    await user.keyboard("3");
    await waitFor(() => expect(answered).toEqual(["good"]));
    localStorage.removeItem("lla.review.typeWhatYouHear");
  });
});
