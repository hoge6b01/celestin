# Answer checker (spec 023a and 023b)

The answer checker gives a learner a deterministic result on a bound exercise or choice card. The
result and its source are shown on the board; the tutor may explain them, but cannot decide them.
It runs in the text parcours and révision. Discussion choices remain ordinary unbound selections;
voice checking and chat answer candidates (023c) are planned, not implemented.

## Keys in the pack

A pack may carry a key under an exercise in its exercises section. The key label follows the course
language (`Clé`, `Key`, `Sleutel`, `Schlüssel`); the grammar uses the same type names in all four:
`number`, `expression`, `interval`, `set`, `point`, `word`, `choice` and `mapping`. For example,
a synthetic German exercise may end with `**Schlüssel:** number 3740 m`. These lines are material
solutions, not model guesses. Explicit rounding, tolerance and required forms can be represented
when supported. If the exercise requires a specific unit, including the next larger or smaller
unit, authoring records that requirement as `form unit`. A key can also carry a supported
mathematical task for an independent calculation.
The pack parser validates the grammar and reports key issues; authoring repairs invalid keys within
its repair budget and removes unresolved invalid keys, recording a point to check. The editor
rejects invalid keys. Keys are parsed into the curriculum cache by chapter and content version.
The content view reports key status for its badges; the key is not sent as a card field.

A refused unknown exercise reference returns only the available usable references to the tutor;
the rejected reference is logged without a key value. The binder tolerates a leading `§` and
missing or extra spacing before a subquestion, while preserving the canonical key reference.

An independently computed result that agrees with a material key is marked `agrees`; a conflict
is `needs_review`, cannot be submitted, and is shown with a review notice. A key does not make
figure-dependent or otherwise unsupported work automatically checkable. Authoring copies material
solutions; it does not invent a missing answer or calculate one as a replacement.

## Binding and submitting

`display_board` may receive `check.exercise`, an exact pack reference, or `check.task`, a supported
compute/solve variant. `services/tools/bind.py` resolves the exercise in the current parcours section
or révision scope. In a multi-chapter révision `check.chapter` identifies the course chapter;
`check.section` disambiguates its covering section. A variant needs both unless only one section
is in scope; parcours ignores these fields. For a material exercise it cuts the original statement from the pack
without the solution or key; interleaved per-part solutions stop only the current part, so the next
part retains the shared introduction and its own statement. For a supported task it builds the
statement and key deterministically.
An opaque `exercise_id` and a pending presentation are created only for a usable binding. A missing
key, ambiguous scope, unsupported task or incompatible choice remains unbound; `needs_review` has
no submit ID. Model-provided `check` metadata and keys are not exposed as answers to the browser.

A successful stored turn persists its presentation with the transcript and emits `turn.stored` with
the IDs that became eligible. A streamed card is not submittable until then. Reload reads eligibility
and the stored submissions; interrupted or failed turns do not grant it. Old choice cards without a
binding retain their ordinary uncoloured selection and no checker feedback. The notebook displays
stored cards and verdicts read-only.

For a bound card, `POST /api/answers` takes `exercise_id`, `request_id`, `answer` (1–200 characters)
and `source` (`card` or `choice`). The server verifies ownership, content version and the live
conversation's eligibility, then calls `app.domain.answers.check.check` (the deterministic
`check_answer` operation; it is **not** a model tool). The submission and transcript entry are
written together under the conversation guard. Repeating an identical request ID returns the same
result; changing its payload conflicts. A busy conversation can be retried with the same ID. A
subsequent message-less tutor turn reads the stored submission in the course language; a failed
turn does not erase the stored result.

## Révision record and review labels (023b)

A new révision submission with a recordable verdict writes `exercise_results` in the same
transaction as the submission and transcript. Retries with the same request id do not duplicate it;
older submissions are not backfilled. A result belongs to the chapter's content version. Current
versions are read; deletion cascades from the submission, user, course or chapter, while deleting a
conversation leaves the result with a null conversation id. Results never change the student's
`revision_results` self-assessment or progress. Parcours submissions stay in their transcript.

Materials can explicitly mark an exercise after its heading using `**Rappel:**`, `**Review:**`,
`**Herhaling:**` or `**Wiederholung:**`, followed by the material's own 1–60 character text. The
mark applies to all parts and never appears in a card statement. Invalid labels are repaired during
authoring or dropped without a verification item; the pack editor rejects them. Nothing is inferred.
The student can override a label in the Bilan, per exercise number and current content version;
clearing the override restores the material label. A progress reset keeps it; changing the pack
leaves the old version's override behind. Variants cannot be labelled.

The revision state message shows the latest checked results per section, newest first, at most five
per section, with review exercises in their own group. The Bilan shows all, with verdict, source and
date and controls to correct pack labels. Neither view exposes answers or keys. The label endpoint
is `PUT /api/courses/{course_id}/revision/labels`, with `chapter_id`, `exercise` and `review` (boolean
or null to clear); part references normalize to the exercise number.

## Results and limits

For a unitless key, an answer with an extra unit gets `unit_differs` only when its numeric value
matches; a wrong value remains `incorrect`, while insufficient precision or inconclusive comparison
keeps its own verdict.

The response includes `verdict` and `basis`: `material`, `computed`, or `both`. Verdicts include
`correct`, `incorrect`, `unreadable`, `precision`, `unit_differs`, `form_differs`,
`form_unchecked`, and `undecided`. A `form_differs` result with `reason: required_unit` gets a specific required-unit message; other
form differences keep the generic form message. An unreadable answer can carry an example of the expected form;
an unsupported or inconclusive comparison is `undecided`, not a guessed verdict. `needs_review` is
a card status rather than a verdict. The board's localized result and source are authoritative.

Readers use the course's notation, exact arithmetic where supported, and explicit units, forms and
rounding rules. Algebra is limited to the supported expression classes; resource limits and a
cooperative 50 ms budget can make a result undecidable, and an individual non-interruptible
operation is not a hard 50 ms deadline. A checker exception is also `undecided`, without logging the
answer or key. There is no general free-prose answer judge. The tutor can still see material
solutions in its prompt: withholding them in free text is a prompt rule measured by probes, not a
universal leak filter.

## Verification

Backend case tables and tests cover parsers, keys, bindings, submissions, persistence and eligibility;
`cd frontend && npm run e2e` runs a disposable synthetic instance and Playwright against a stub model.
`backend/.venv/bin/python evals/check_exercise.py --run` is an opt-in paid model probe; without the
flag or `OPENAI_API_KEY` it skips. The command `cd backend && .venv/bin/python -m scripts.probe --checker --language fr` runs the
synthetic checker probe for a chosen course language; `--dry-run` makes no
model call. The owner manually evaluates every post-submission response for correct verdict direction,
source, no independent judgment and no repeated card; all four languages must pass (decisions §14.3).
On 27 November 2026 the owner reported passing gpt-6.1-sol runs in all four languages and the German
acceptance eval. Real-model behavior is measured, not a guarantee for another model.
