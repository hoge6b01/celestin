// @vitest-environment jsdom
import {
  act,
  cleanup,
  fireEvent,
  render,
  renderHook,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import cases from "../../../../../backend/tests/fixtures/answer_cases.json";
import { ApiError } from "@/lib/tutor/client";
import { withLocale } from "@/test/locale";
import type {
  Basis,
  BoardCard,
  CardSubmission,
  StoredEntry,
  TutorEvent,
  Verdict,
} from "@/lib/tutor/types";
import { CardView, VerdictLine } from "../whiteboard";
import {
  applySubmission,
  EMPTY_SESSION,
  markInterrupted,
  reduce,
  sessionFromEntries,
  useTutorSession,
} from "../use-tutor-session";

const exercise = (id: string, eligible?: boolean): BoardCard => ({
  kind: "exercise",
  title: "T",
  statement: "S",
  exercise_id: id,
  ...(eligible === undefined ? {} : { eligible }),
});
const result: CardSubmission = {
  submission_id: "s",
  exercise_id: "one",
  answer: "374",
  verdict: "correct",
  basis: "material",
};
const show = (card: BoardCard): StoredEntry => ({
  kind: "tool",
  name: "display_board",
  arguments: { card },
  marker: "board",
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("bound answer cards", () => {
  it("marks only pending cards unavailable on errors and stopped turns", () => {
    let state = reduce(EMPTY_SESSION, {
      event: "board.set",
      card: exercise("one", true),
      marker: "stored",
    });
    state = reduce(state, { event: "board.set", card: exercise("two"), marker: "pending" });
    for (const stopped of [
      reduce(state, { event: "error", code: "provider", message: "failed" }),
      reduce(state, { event: "turn.end", reason: "cancelled", usage: {} }),
      markInterrupted(state),
    ]) {
      expect(stopped.boards[0]).toMatchObject({ eligible: true });
      expect(stopped.boards[1]).toMatchObject({ eligible: false, reason: "turn_not_stored" });
      expect(stopped.board).toMatchObject({ exercise_id: "two", eligible: false });
    }
  });

  it("does not repeat the source when a correct answer matches the material", () => {
    const { rerender } = render(<VerdictLine submission={result} />);
    expect(screen.getByRole("status").querySelectorAll("p")).toHaveLength(1);
    rerender(<VerdictLine submission={{ ...result, basis: "both" }} />);
    expect(screen.getByRole("status").querySelectorAll("p")).toHaveLength(2);
  });

  it("distinguishes closed and full revisions in cards and submission failures", async () => {
    await withLocale("de", async () => {
      const submit = vi.fn(async () => {
        throw new ApiError("exercise_unavailable", "server", 409, [], "revision_closed");
      });
      const { rerender } = render(
        <CardView
          card={{ ...exercise("one", false), reason: "revision_closed" } as BoardCard}
          onSubmit={submit}
        />,
      );
      expect(screen.getByText("Diese Wiederholung ist beendet.")).toBeTruthy();
      rerender(
        <CardView
          card={{ ...exercise("one", false), reason: "revision_full" } as BoardCard}
          onSubmit={submit}
        />,
      );
      expect(screen.getByText("Diese Wiederholung ist voll.")).toBeTruthy();
      rerender(<CardView card={exercise("one", true)} onSubmit={submit} />);
      const input = screen.getByRole("textbox");
      fireEvent.change(input, { target: { value: "374" } });
      fireEvent.submit(input.closest("form")!);
      expect((await screen.findByRole("alert")).textContent).toBe(
        "Diese Wiederholung ist beendet.",
      );
      rerender(
        <CardView
          card={{
            kind: "check_question",
            question: "Q",
            options: [{ id: "A", text: "A" }],
            exercise_id: "two",
            eligible: false,
            reason: "revision_closed",
          }}
          onSubmit={submit}
        />,
      );
      expect(screen.getByText("Diese Wiederholung ist beendet.")).toBeTruthy();
    });
  });
  it("enables only stored ids and updates a non-current card; replay restores its verdict", () => {
    let state = reduce(EMPTY_SESSION, { event: "board.set", card: exercise("one"), marker: "one" });
    state = reduce(state, { event: "board.set", card: exercise("two"), marker: "two" });
    state = reduce(state, { event: "turn.stored", exercise_ids: ["one"], message_id: null });
    expect(state.boards[0]).toMatchObject({ eligible: true });
    expect(state.boards[1]).toMatchObject({ eligible: false });
    state = applySubmission(state, result);
    expect(state.boards[0]).toMatchObject({ submission: result });
    expect(state.board).toMatchObject({ exercise_id: "two" });
    const restored = sessionFromEntries([
      show(exercise("one", true)),
      show(exercise("two", true)),
      { kind: "submission", ...result },
    ]);
    expect(restored.boards[0]).toMatchObject({ eligible: true, submission: result });
    expect(restored.board).toMatchObject({ exercise_id: "two" });
  });
  it("disables the field while streaming and until stored", () => {
    const submit = vi.fn(async () => {});
    const { rerender } = render(<CardView card={exercise("one")} onSubmit={submit} />);
    const input = screen.getByRole("textbox");
    expect(input.hasAttribute("disabled")).toBe(true);
    rerender(<CardView card={exercise("one", true)} onSubmit={submit} busy />);
    expect(input.hasAttribute("disabled")).toBe(true);
    rerender(<CardView card={exercise("one", true)} onSubmit={submit} />);
    expect(input.hasAttribute("disabled")).toBe(false);
    fireEvent.change(input, { target: { value: "374" } });
    fireEvent.submit(input.closest("form")!);
    expect(submit).toHaveBeenCalledWith("one", "374", "card");
  });
  it("submits choice identifiers and ignores legacy feedback", () => {
    const submit = vi.fn(async () => {});
    const card = {
      kind: "check_question" as const,
      question: "(A) 3, (B) 4",
      options: [
        { id: "A", text: "A" },
        { id: "B", text: "B" },
      ],
      exercise_id: "one",
      eligible: true,
      correct_option_id: "A",
      feedback: "secret",
    };
    render(<CardView card={card} onSubmit={submit} />);
    fireEvent.click(screen.getByRole("button", { name: "B" }));
    expect(submit).toHaveBeenCalledWith("one", "B", "choice");
    expect(screen.queryByText("secret")).toBeNull();
    expect(screen.getByRole("button", { name: "A" }).className).not.toContain("success");
  });
  it("shows expected form and the revision-full note accessibly", () => {
    const { rerender } = render(
      <CardView
        card={
          {
            ...exercise("one", true),
            submission: { ...result, verdict: "unreadable", expected: "1,5" },
          } as BoardCard
        }
      />,
    );
    expect(screen.getByRole("status").textContent).toContain("1,5");
    rerender(<CardView card={exercise("one", false)} revision onSubmit={vi.fn()} />);
    expect(screen.getByText(/révision est pleine/)).toBeTruthy();
  });
  it.each(["fr", "en", "nl", "de"] as const)(
    "renders every verdict and source in %s",
    async (language) => {
      await withLocale(language, () => {
        const verdicts: Verdict[] = [
          "correct",
          "incorrect",
          "unreadable",
          "precision",
          "unit_differs",
          "form_differs",
          "form_unchecked",
          "undecided",
        ];
        const bases: Basis[] = ["material", "computed", "both"];
        for (const verdict of verdicts)
          for (const basis of bases) {
            const { unmount } = render(<VerdictLine submission={{ ...result, verdict, basis }} />);
            const status = screen.getByRole("status");
            expect(status.getAttribute("lang")).toBe(language);
            expect(status.textContent?.trim().length).toBeGreaterThan(12);
            unmount();
          }
      });
    },
  );
  it.each(["fr", "en", "nl", "de"] as const)(
    "passes shared answer-case notation unchanged in %s",
    async (language) => {
      await withLocale(language, () => {
        const examples = cases.filter(
          (entry) =>
            "answers" in entry &&
            entry.answers &&
            ["number", "set", "point", "interval", "expression", "mapping"].includes(entry.kind),
        );
        for (const entry of examples) {
          const answer = entry.answers?.[language];
          if (!answer) continue;
          const submit = vi.fn(async () => {});
          const { unmount } = render(<CardView card={exercise("one", true)} onSubmit={submit} />);
          const input = screen.getByRole("textbox");
          fireEvent.change(input, { target: { value: answer } });
          fireEvent.submit(input.closest("form")!);
          expect(submit).toHaveBeenCalledWith("one", answer, "card");
          unmount();
        }
      });
    },
  );
});

describe("submission transport", () => {
  it("retries busy with the same id, stores the verdict and starts a message-less turn", async () => {
    // randomUUID is unavailable on non-secure LAN origins; getRandomValues still works.
    vi.stubGlobal("crypto", { getRandomValues: (bytes: Uint8Array) => bytes.fill(10) });
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ code: "conversation_busy", message: "busy" }), {
          status: 409,
        }),
      )
      .mockResolvedValueOnce(new Response(JSON.stringify(result), { status: 200 }));
    const transport = vi.fn(async function* (): AsyncGenerator<TutorEvent> {
      yield { event: "turn.start", turn_id: "t" };
      yield { event: "turn.end", reason: "end", usage: {} };
    });
    const initialState = sessionFromEntries([show(exercise("one", true))]);
    const { result: hook } = renderHook(() =>
      useTutorSession({
        courseId: "course",
        initialProgress: { done: [], active: null, skipped: [] },
        transport,
        initialState,
      }),
    );
    await act(async () => {
      await hook.current.submit("one", "374", "card");
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    const sent = fetchMock.mock.calls.map(
      (call) => JSON.parse(String(call[1]?.body)) as { request_id: string },
    );
    expect(sent[0]?.request_id).toBe(sent[1]?.request_id);
    expect(sent[0]).not.toHaveProperty("message_id");
    expect(sent[0]?.request_id).toBe("0a".repeat(16));
    expect(transport).toHaveBeenCalledWith({ message: null }, expect.any(AbortSignal));
    await waitFor(() => expect(hook.current.board).toMatchObject({ submission: result }));
  });
  it("surfaces a full revision without starting a tutor turn", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({ code: "exercise_unavailable", reason: "revision_full", message: "full" }),
        { status: 409 },
      ),
    );
    const transport = vi.fn(async function* (): AsyncGenerator<TutorEvent> {});
    const initialState = sessionFromEntries([show(exercise("one", true))]);
    const { result: hook } = renderHook(() =>
      useTutorSession({
        courseId: "course",
        initialProgress: { done: [], active: null, skipped: [] },
        transport,
        initialState,
      }),
    );
    let caught: unknown;
    await act(async () => {
      try {
        await hook.current.submit("one", "374", "card");
      } catch (error) {
        caught = error;
      }
    });
    expect(caught).toBeInstanceOf(ApiError);
    expect((caught as ApiError).reason).toBe("revision_full");
    expect(transport).not.toHaveBeenCalled();
  });
});

it.each([
  ["fr", "La valeur est correcte ; donne-la dans l’unité demandée."],
  ["en", "The value is correct; give it in the required unit."],
  ["nl", "De waarde klopt; geef ze in de gevraagde eenheid."],
  ["de", "Der Wert stimmt; gib ihn in der verlangten Einheit an."],
] as const)("shows the required-unit verdict in %s", async (language, message) => {
  await withLocale(language, () => {
    const { rerender } = render(
      <VerdictLine submission={{ ...result, verdict: "form_differs", reason: "required_unit" }} />,
    );
    expect(screen.getByRole("status").textContent).toContain(message);
    rerender(<VerdictLine submission={{ ...result, verdict: "form_differs", reason: null }} />);
    expect(screen.getByRole("status").textContent).not.toContain(message);
  });
});

it("restores the required-unit message from a stored submission", async () => {
  await withLocale("de", () => {
    const restored = sessionFromEntries([
      show(exercise("one", true)),
      { kind: "submission", ...result, verdict: "form_differs", reason: "required_unit" },
    ]);
    expect(restored.board).not.toBeNull();
    render(<CardView card={restored.board!} />);
    expect(screen.getByRole("status").textContent).toContain(
      "Der Wert stimmt; gib ihn in der verlangten Einheit an.",
    );
  });
});

it("colours correct and incorrect verdicts with decorative symbols, leaving others neutral", () => {
  const { rerender } = render(<VerdictLine submission={result} />);
  const status = screen.getByRole("status");
  const line = () => status.querySelector("p")!;
  expect(line().className).toContain("var(--success)");
  expect(line().querySelector('[aria-hidden="true"]')?.textContent).toBe("✓");
  expect(line().lastChild?.textContent).toBe("Correspond à la solution dans ton cours.");

  rerender(<VerdictLine submission={{ ...result, verdict: "incorrect" }} />);
  expect(line().className).toContain("var(--destructive)");
  expect(line().querySelector('[aria-hidden="true"]')?.textContent).toBe("✗");
  expect(line().lastChild?.textContent).toBe("La réponse est incorrecte.");

  for (const verdict of [
    "unreadable",
    "precision",
    "unit_differs",
    "form_differs",
    "form_unchecked",
    "undecided",
  ] as const) {
    rerender(<VerdictLine submission={{ ...result, verdict }} />);
    expect(line().className).not.toMatch(/success|destructive/);
    expect(line().querySelector('[aria-hidden="true"]')).toBeNull();
  }
});
