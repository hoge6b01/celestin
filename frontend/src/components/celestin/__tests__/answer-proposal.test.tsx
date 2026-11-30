// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/tutor/client";
import type { ExerciseCard, TutorEvent } from "@/lib/tutor/types";
import { withLocale } from "@/test/locale";
import { AnswerProposal } from "../answer-proposal";
import { Entry } from "../transcript";
import { CardView } from "../whiteboard";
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
  it("activates only on matching stored signal and marks the proposal used on submission", () => {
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

it("marks only the matching proposal and leaves the other confirmable live and after reload", async () => {
  const first = { ...event, exercise_id: "one", answer: "3,8 cm" };
  const second = { ...event, exercise_id: "two", answer: "6,7 km" };
  let state = reduce(EMPTY_SESSION, { event: "board.set", card: card("one", true), marker: "" });
  state = reduce(state, { event: "board.set", card: card("two", true), marker: "" });
  state = appendLearner(state, "a) 3,8 cm, b) 6,7 km");
  state = reduce(state, first);
  state = reduce(state, second);
  state = reduce(state, { event: "turn.stored", exercise_ids: [], message_id: "m" });
  state = applySubmission(state, {
    ...submission,
    exercise_id: "one",
    answer: "3,8 cm",
    message_id: "m",
  });
  expect(learner(state).proposals?.map((p) => p.used)).toEqual([true, false]);
  const restored = sessionFromEntries([
    { kind: "tool", name: "display_board", arguments: { card: card("one", true) } },
    { kind: "tool", name: "display_board", arguments: { card: card("two", true) } },
    { kind: "learner", id: "m", text: "a) 3,8 cm, b) 6,7 km" },
    {
      kind: "tool",
      name: "propose_answer",
      message_id: "m",
      arguments: { exercise_id: "one", answer: "3,8 cm" },
    },
    {
      kind: "tool",
      name: "propose_answer",
      message_id: "m",
      arguments: { exercise_id: "two", answer: "6,7 km" },
    },
    { kind: "submission", ...submission, exercise_id: "one", answer: "3,8 cm", message_id: "m" },
  ]);
  expect(learner(restored).proposals?.map((p) => [p.used, p.stored])).toEqual([
    [true, true],
    [false, true],
  ]);
  await withLocale("de", async () => {
    const submit = vi.fn(async () => {});
    const { rerender } = render(
      <Entry
        entry={learner(state)}
        onShowBoard={() => {}}
        proposalControls={{ boards: state.boards, busy: false, submit }}
      />,
    );
    expect(screen.getByText("Geprüft")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Prüfen" }).hasAttribute("disabled")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Prüfen" }));
    expect(submit).toHaveBeenCalledWith("two", "6,7 km", "chat", "m");
    rerender(
      <Entry
        entry={learner(restored)}
        onShowBoard={() => {}}
        proposalControls={{ boards: restored.boards, busy: false, submit }}
      />,
    );
    expect(screen.getByRole("button", { name: "Prüfen" }).hasAttribute("disabled")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "Prüfen" }));
    expect(submit).toHaveBeenCalledTimes(2);
  });
});

it("prefers a matching unconsumed proposal and otherwise uses the first unconsumed one", () => {
  let state = appendLearner(EMPTY_SESSION, "a b");
  state = reduce(state, event);
  state = reduce(state, { ...event, exercise_id: "two", answer: "b" });
  state = reduce(state, { event: "turn.stored", exercise_ids: [], message_id: "m" });
  state = applySubmission(state, { ...submission, answer: "b", message_id: "m" });
  expect(learner(state).proposals?.map((p) => p.used)).toEqual([false, true]);
  state = applySubmission(state, {
    ...submission,
    exercise_id: "changed",
    answer: "a",
    message_id: "m",
  });
  expect(learner(state).proposals?.map((p) => p.used)).toEqual([true, true]);
});

it("does not change unknown card eligibility when replaying a proposal", async () => {
  const unknown = { kind: "exercise" as const, title: "T", statement: "S", exercise_id: "one" };
  const restored = sessionFromEntries([
    { kind: "tool", name: "display_board", arguments: { card: unknown } },
    { kind: "learner", id: "m", text: "374" },
    {
      kind: "tool",
      name: "propose_answer",
      message_id: "m",
      arguments: { exercise_id: "one", answer: "374" },
    },
  ]);
  expect(restored.boards[0]).toEqual(unknown);
  expect(learner(restored).proposals?.[0]?.stored).toBe(true);
  await withLocale("de", () => {
    render(<CardView card={restored.boards[0]!} onSubmit={vi.fn()} />);
    expect(screen.queryByText("Diese Aufgabe kann hier nicht mehr geprüft werden.")).toBeNull();
  });
});
