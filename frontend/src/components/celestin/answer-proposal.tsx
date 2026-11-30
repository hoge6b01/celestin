import { useId, useState } from "react";
import { ApiError } from "@/lib/tutor/client";
import { m } from "@/paraglide/messages";
import type { AnswerProposal as Proposal, BoardCard } from "@/lib/tutor/types";

export type ProposalControls = {
  boards: BoardCard[];
  busy: boolean;
  submit: (exerciseId: string, answer: string, source: "chat", messageId: string) => Promise<void>;
};

export function AnswerProposal({
  proposal,
  controls,
}: {
  proposal: Proposal;
  controls: ProposalControls;
}) {
  const id = useId();
  const [answer, setAnswer] = useState(proposal.answer);
  const [exercise, setExercise] = useState(proposal.exerciseId);
  const [error, setError] = useState<string | null>(null);
  const cards = controls.boards.filter(
    (card) =>
      (card.kind === "exercise" || card.kind === "check_question") &&
      card.exercise_id &&
      card.eligible === true,
  );
  const eligible = cards.some(
    (card) =>
      (card.kind === "exercise" || card.kind === "check_question") && card.exercise_id === exercise,
  );
  const disabled = !proposal.stored || proposal.used || controls.busy;
  return (
    <form
      aria-label={m.proposal_label()}
      className="ml-auto mt-2 max-w-[85%] space-y-2 rounded-lg border border-border bg-card p-3 text-sm"
      onSubmit={(event) => {
        event.preventDefault();
        if (disabled || !eligible || !answer.trim() || answer.length > 200) return;
        setError(null);
        void controls
          .submit(exercise, answer.trim(), "chat", proposal.messageId)
          .catch((err: unknown) =>
            setError(
              err instanceof ApiError && err.code === "exercise_unavailable"
                ? m.proposal_unavailable()
                : err instanceof ApiError
                  ? err.message
                  : m.answer_failed(),
            ),
          );
      }}
    >
      <p className="font-semibold">{m.proposal_label()}</p>
      {proposal.used ? (
        <p>{m.proposal_checked()}</p>
      ) : (
        <>
          <label className="block" htmlFor={`${id}-answer`}>
            {m.proposal_answer()}
          </label>
          <input
            id={`${id}-answer`}
            className="w-full rounded border border-border bg-background px-2 py-1"
            value={answer}
            onChange={(event) => setAnswer(event.target.value)}
            minLength={1}
            maxLength={200}
            disabled={disabled}
          />
          <label className="block" htmlFor={`${id}-exercise`}>
            {m.proposal_exercise()}
          </label>
          <select
            id={`${id}-exercise`}
            className="w-full rounded border border-border bg-background px-2 py-1"
            value={exercise}
            onChange={(event) => setExercise(event.target.value)}
            disabled={disabled}
          >
            {!eligible && <option value={exercise}>{m.proposal_unavailable()}</option>}
            {cards.map((card) => {
              if (card.kind !== "exercise" && card.kind !== "check_question") return null;
              return (
                <option key={card.exercise_id} value={card.exercise_id ?? ""}>
                  {card.exercise_ref ? `${card.exercise_ref} — ` : ""}
                  {card.kind === "exercise" ? card.statement : card.question}
                </option>
              );
            })}
          </select>
          <button
            type="submit"
            disabled={disabled || !eligible || !answer.trim()}
            className="rounded bg-primary px-3 py-1 text-primary-foreground disabled:opacity-50"
          >
            {m.proposal_check()}
          </button>
          {!proposal.stored && <p>{m.proposal_unavailable()}</p>}
        </>
      )}
      {error && <p role="alert">{error}</p>}
    </form>
  );
}
