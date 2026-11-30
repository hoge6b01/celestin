// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/tutor/client";
import type { ExerciseCard, TutorEvent } from "@/lib/tutor/types";
import { withLocale } from "@/test/locale";
import { AnswerProposal } from "../answer-proposal";
import { Entry } from "../transcript";
import {
  appendLearner,
  applySubmission,
  EMPTY_SESSION,
  reduce,
  sessionFromEntries,
  useTutorSession,
} from "../use-tutor-session";

const card = (id: string, eligible: boolean): ExerciseCard => ({
  kind: "exercise",
  title: id,
  statement: `Aufgabe ${id}`,
  exercise_id: id,
  eligible,
});
const event = {
  event: "answer.proposed",
  exercise_id: "one",
  answer: "374",
  message_id: "m",
  marker: "",
} as const;
const proposal = { exerciseId: "one", answer: "374", messageId: "m", stored: true, used: false };
const submission = {
  submission_id: "s",
  exercise_id: "two",
  verdict: "correct",
  basis: "material",
} as const;
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function learner(state: ReturnType<typeof reduce>) {
  const entry = state.entries.find((item) => item.role === "learner" && item.messageId === "m");
  if (!entry || entry.role !== "learner") throw new Error("learner missing");
  return entry;
}

describe("chat proposals", () => {
  it("activates only on matching stored signal and marks all proposals used on submission", () => {
    let state = appendLearner(EMPTY_SESSION, "374");
    state = reduce(state, event);
    expect(learner(state).proposals?.[0]?.stored).toBe(false);
    state = reduce(state, { event: "turn.stored", exercise_ids: [], message_id: "other" });
    expect(learner(state).proposals?.[0]?.stored).toBe(false);
    state = reduce(state, { event: "turn.stored", exercise_ids: [], message_id: "m" });
    expect(learner(state).proposals?.[0]?.stored).toBe(true);
    state = applySubmission(state, { ...submission, answer: "374", message_id: "m" });
    expect(learner(state).proposals?.[0]?.used).toBe(true);
  });

  it("replays a proposal and the chat submission after reload", () => {
    const base = [
      { kind: "tool", name: "display_board", arguments: { card: card("one", true) } },
      { kind: "learner", id: "m", text: "374" },
      {
        kind: "tool",
        name: "propose_answer",
        message_id: "m",
        arguments: { exercise_id: "one", answer: "374" },
      },
    ] as const;
    const pending = sessionFromEntries([...base]);
    expect(learner(pending).proposals?.[0]).toMatchObject({ stored: true, used: false });
    const finished = sessionFromEntries([
      ...base,
      { kind: "submission", ...submission, answer: "374", message_id: "m" },
    ]);
    expect(learner(finished).proposals?.[0]?.used).toBe(true);
  });

  it("lets the learner correct answer and eligible exercise", async () => {
    await withLocale("de", async () => {
      const submit = vi.fn(async () => {});
      render(
        <AnswerProposal
          proposal={proposal}
          controls={{
            boards: [
              { ...card("one", true), exercise_ref: "6.1.1" },
              card("two", true),
              card("three", false),
            ],
            busy: false,
            submit,
          }}
        />,
      );
      expect(screen.getByRole("option", { name: "6.1.1 — Aufgabe one" })).toBeTruthy();
      fireEvent.change(screen.getByLabelText("Deine Antwort"), { target: { value: "375 m" } });
      fireEvent.change(screen.getByLabelText("Aufgabe auswählen"), { target: { value: "two" } });
      fireEvent.click(screen.getByRole("button", { name: "Prüfen" }));
      expect(submit).toHaveBeenCalledWith("two", "375 m", "chat", "m");
      expect(screen.queryByRole("option", { name: "Aufgabe three" })).toBeNull();
    });
  });

  it("disables unstored, unavailable and busy proposals and shows a 409", async () => {
    await withLocale("de", async () => {
      const submit = vi.fn(async () => {
        throw new ApiError("exercise_unavailable", "gone", 409);
      });
      const controls = { boards: [card("one", true)], busy: false, submit };
      const { rerender } = render(
        <AnswerProposal proposal={{ ...proposal, stored: false }} controls={controls} />,
      );
      expect(screen.getByRole("button", { name: "Prüfen" }).hasAttribute("disabled")).toBe(true);
      rerender(
        <AnswerProposal
          proposal={proposal}
          controls={{ ...controls, boards: [card("one", false)] }}
        />,
      );
      expect(screen.getByRole("button", { name: "Prüfen" }).hasAttribute("disabled")).toBe(true);
      rerender(<AnswerProposal proposal={proposal} controls={{ ...controls, busy: true }} />);
      expect(screen.getByRole("button", { name: "Prüfen" }).hasAttribute("disabled")).toBe(true);
      rerender(<AnswerProposal proposal={proposal} controls={controls} />);
      fireEvent.click(screen.getByRole("button", { name: "Prüfen" }));
      expect((await screen.findByRole("alert")).textContent).toBe("Nicht verfügbar");
    });
  });

  it("hides proposals without controls or on spoken messages", () => {
    const entry = { id: "e", role: "learner" as const, text: "374", proposals: [proposal] };
    const { rerender } = render(<Entry entry={entry} onShowBoard={() => {}} />);
    expect(screen.queryByRole("button")).toBeNull();
    rerender(
      <Entry
        entry={{ ...entry, spoken: true }}
        onShowBoard={() => {}}
        proposalControls={{ boards: [card("one", true)], busy: false, submit: vi.fn() }}
      />,
    );
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("posts chat message id and follows with a tutor turn", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(new Response(JSON.stringify(submission), { status: 200 }));
    const transport = vi.fn(async function* (): AsyncGenerator<TutorEvent> {
      yield { event: "turn.end", reason: "end", usage: {} };
    });
    const initialState = sessionFromEntries([
      { kind: "tool", name: "display_board", arguments: { card: card("two", true) } },
      { kind: "learner", id: "m", text: "374" },
      {
        kind: "tool",
        name: "propose_answer",
        message_id: "m",
        arguments: { exercise_id: "two", answer: "374" },
      },
    ]);
    const { result } = renderHook(() =>
      useTutorSession({
        courseId: "c",
        initialProgress: { done: [], active: null, skipped: [] },
        transport,
        initialState,
      }),
    );
    await act(async () => {
      await result.current.submit("two", "375", "chat", "m");
    });
    expect(JSON.parse(String(fetchMock.mock.calls[0]?.[1]?.body))).toMatchObject({
      exercise_id: "two",
      answer: "375",
      source: "chat",
      message_id: "m",
    });
    expect(result.current.board).toMatchObject({ submission: { ...submission, answer: "375" } });
    expect(transport).toHaveBeenCalledWith({ message: null }, expect.any(AbortSignal));
  });
});

it.each([
  ["fr", "Réponse du chat", "Vérifiée"],
  ["en", "Answer from chat", "Checked"],
  ["nl", "Antwoord uit de chat", "Gecontroleerd"],
  ["de", "Antwort aus dem Chat", "Geprüft"],
] as const)("shows proposal copy in %s", async (language, label, checked) => {
  await withLocale(language, () => {
    render(
      <AnswerProposal
        proposal={{ ...proposal, used: true }}
        controls={{ boards: [], busy: false, submit: vi.fn() }}
      />,
    );
    expect(screen.getByText(label)).toBeTruthy();
    expect(screen.getByText(checked)).toBeTruthy();
  });
});

it("does not create proposals during voice", () => {
  const state = reduce(appendLearner(EMPTY_SESSION, "374", true), { event: "voice.on" });
  expect(
    reduce(state, event).entries.some(
      (entry) => entry.role === "learner" && entry.proposals?.length,
    ),
  ).toBe(false);
});

it.each(["card", "choice"] as const)("omits message_id for %s submissions", async (source) => {
  const fetchMock = vi
    .spyOn(globalThis, "fetch")
    .mockResolvedValue(new Response(JSON.stringify(submission), { status: 200 }));
  const transport = vi.fn(async function* (): AsyncGenerator<TutorEvent> {
    yield { event: "turn.end", reason: "end", usage: {} };
  });
  const initialState = sessionFromEntries([
    { kind: "tool", name: "display_board", arguments: { card: card("two", true) } },
  ]);
  const { result } = renderHook(() =>
    useTutorSession({
      courseId: "c",
      initialProgress: { done: [], active: null, skipped: [] },
      transport,
      initialState,
    }),
  );
  await act(async () => {
    await result.current.submit("two", "375", source);
  });
  const body = JSON.parse(String(fetchMock.mock.calls[0]?.[1]?.body));
  expect(body.source).toBe(source);
  expect(body).not.toHaveProperty("message_id");
});
