# Spec 023 — Answer checker: tasks (stage 023c)

Plan for **stage 023c only**: chat candidates. Requirements R3.3 (023c part), design §3.11
(`source: "chat"`), §3.17, D17, `decisions.md` §13.3 (F3) and §14.1 (N1). 023a (`tasks.md`) and
023b (`tasks-023b.md`) are complete. Voice checking stays a later spec.
Branch: `feature/023-answer-checker`. Status: **plan approved by the owner (29.11.2026), D25–D28 accepted**.

Rules for every phase (as 023a/023b):
- Backend `cd backend && uv run pytest -q`, frontend `npm run typecheck && npm run lint && npm test`
  green at each phase end. Outputs not touched by a task stay byte-identical; every pin change is
  deliberate and its diff read.
- Every per-language table gets `fr`, `en`, `nl`, `de` rows (`by_language`); new catalog keys in
  all four `messages/*.json`.
- Nothing logs an answer, a candidate, a learner message, a key or material text.
- The key never leaves the server (D1). The model can neither submit nor grade: `propose_answer`
  only offers the student a confirmation; the submission is the student's `POST /api/answers`.

## What the code does today (research for this plan)

- `LearnerEntry` is `{kind, text}`; `conversations.opening` creates it for parcours
  (`seance.open_turn`), révision (`revision.turn_entries`) and discussion.
- `TurnStored` already has `message_id: str | None = None`; the `on_complete` hooks in
  `routes/chat.py` and `routes/revision.py` return only the eligible exercise ids, and
  `api/sse.py` sends `TurnStored(exercise_ids=stored)`.
- **The model never sees an exercise id**: `bind()` returns `BoardSet(output=None)`, and
  `history.to_provider_input` passes the card through `clean_card`, which drops `exercise_id`.
  Design §3.17's `propose_answer(exercise_id)` has nothing to refer to (D25).
- `registry._MODE_TOOLS`: parcours 6 tools, révision `display_board, clear_board, record_result`,
  discussion board only. `realtime_declarations` = the same lists minus `strict`, so a new tool
  would reach voice unless excluded; `/api/voice/tool` runs `registry.execute` by name.
- `answer_submissions.source` has `CHECK source in ('card','choice')` (migration 0015);
  `SubmitAnswerRequest.source: Literal["card", "choice"]`.
- Tool outcome → SSE event in `tool_events.event_of`; event → stored `ToolEntry` in
  `conversations.entries_from_events`; stored entry → read view through the registry's
  `shown` hook.

## Decisions this plan proposes (owner approval with the plan)

Design §10 asks only to confirm the message-id change; these complete §3.17. Phase 0 writes them
into `design.md` §3.17 and `decisions.md` §18.

| | Decision |
| --- | --- |
| D25 | **The model learns the exercise id.** A bound `display_board` call answers the model `{"exercise_id": "<id>"}` (live and on replay, read from the stored card); an unbound card answers as today. The id is opaque and never authority (D6): eligibility is checked on every proposal and submission. Reason: without it `propose_answer` cannot name an exercise, and naming the card by pack ref fails for variants and colliding révision refs. |
| D26 | **`propose_answer(exercise_id, answer)`.** `answer` must be a verbatim part of the running turn's learner message (compared after Unicode NFC and whitespace collapsing), 1–200 characters. Refused, with a reason in the course language: no learner message in this turn (opening, after a submission); not found in the message; the exercise is unknown, foreign, not eligible or not in this turn's scope (parcours: the live séance's chapter and section; révision: the open run); the exercise was presented in this same turn. Reason: « Ich glaube, es sind 3740 m » would be unreadable whole; a verbatim part keeps the rule that the candidate comes from the student's words, never the model's. |
| D27 | **Server guarantees.** The proposal is a stored tool entry (arguments plus `message_id`) written with the turn; it becomes confirmable with `turn.stored` (`message_id` = that learner entry's id). A confirmation is `POST /api/answers {source: "chat", message_id, exercise_id, answer}`; the server checks ownership and eligibility exactly as for a card (the student may change both the answer and the exercise, so the proposal itself is not re-verified). `message_id` is required for `chat` and refused for `card`/`choice`; stored on the submission and its transcript entry. Reason: what the student confirms is their own input; provenance needs no extra table. |
| D28 | **Scope.** Parcours and révision text turns; appended last in declaration order (after `record_result`); not offered in discussion; excluded from `realtime_declarations` and refused at `/api/voice/tool` (R3.9); a reported turn naming it is refused like any server-owned entry. The tutor speaks no verdict on a proposal and ends its turn after it. |

## Phase 0 — Decisions into the spec

**Goal:** design and decisions describe D25–D28. **Verify:** owner reads the diff.

- [x] 0.1 `design.md`: §3.17 rewritten with D25–D28; §3.11 `source: "chat"` + `message_id`;
  §4 data models (`LearnerEntry.id`, `answer_submissions.message_id`, `propose_answer` entry,
  `answer.proposed` event); §10 « 023c: decided, see §3.17 ». `decisions.md` §18: D25–D28 with
  the reasons above. Requirements unchanged.

  Verification: docs only; backend 6485 passed, 15 skipped; frontend 1889 passed (run by Claude, 29.11.2026). Approved by the owner.

## Phase 1 — Learner message ids and `turn.stored.message_id`

**Goal:** every stored learner entry of a text turn has a server id, and `turn.stored` names it.
**Verify:** `uv run pytest tests/unit/test_conversations*.py tests/integration/test_seance*.py
tests/integration/test_revision*.py -q`; a stub-provider parcours turn streams
`turn.stored {exercise_ids: [...], message_id: "<hex>"}`.

- [x] 1.1 `LearnerEntry.id: str | None` (≤ 64), set by `conversations.opening` (`uuid4().hex`);
  `stored_form` keeps it; old entries without it read unchanged. Never sent to the model:
  `to_provider_input` output byte-identical (existing pins unchanged).
- [x] 1.2 Reported entries (`seance/report`): a learner entry with an `id` is refused or
  stripped, the same way server-owned card fields are; no reported entry ever gets an id.
- [x] 1.3 `on_complete` returns `StoredTurn(exercise_ids, message_id)` (a small dataclass);
  `routes/chat.py`, `routes/revision.py` fill `message_id` from `turn.added`/`added` (null for an
  opening or a post-submission turn); `sse.py` sends it; discussion unchanged (no `turn.stored`
  if it sends none today).
  Tests: id set and persisted in both stores; null without a message; failed store → no event;
  séance split (rollover in the same turn) keeps the id on the learner entry.
- [x] 1.4 Read endpoints (séance, révision) return learner entries with `id`. Frontend
  `types.ts`: `LearnerEntry.id?`, `TurnStored.message_id`. Type tests only.

Verification: full suites run by Claude, 30.11.2026: backend 6489 passed, 15 skipped; frontend 1889 passed. Approved by the owner.

## Phase 2 — The model sees the exercise id; `propose_answer`

**Goal:** in a parcours or révision text turn the model can propose the student's chat answer to
an eligible bound card. **Verify:** `uv run pytest tests/unit/test_propose_answer.py
tests/unit/test_registry*.py tests/unit/test_bind.py -q`; a scripted stub turn calls
`propose_answer` and the stream carries `answer.proposed`.

- [x] 2.1 D25: bound `display_board` output `{"exercise_id": id}`; `display_board` replay reads the
  stored card's `exercise_id` (unbound and old cards replay `{"ok": true}` as today). Deliberate
  changes to transcripts/pins that contain a bound card's output; diff read.
- [x] 2.2 `services/tools/answer.py`: `ProposeAnswerArgs {exercise_id: str ≤ 64, answer: str 1–200}`
  (strict), handler per D26. `TurnContext` gains `learner_message: tuple[id, text] | None` set by
  both routes, and `eligible_exercise(exercise_id)` bound by the controller (presentation
  eligibility for this user and scope; unbound in tests → refused). Refusal texts `_WORDS` per
  language. Outcome `AnswerProposed(exercise_id, answer, message_id, marker)`; marker
  `marker.answer_proposed` in four `domain/messages/*.py`.
  Tests: verbatim part accepted (NFC, whitespace); text not in message; empty/over 200;
  opening turn; after-submission turn; unknown, foreign, ineligible, other section, closed or
  capped révision, card from this same turn; four languages of every refusal.
- [x] 2.3 Registry: `propose_answer` appended last; `_MODE_TOOLS` parcours and révision;
  `realtime_declarations` excludes it; `execute` refuses it in a voice context
  (`bind_checks=False`, or a new explicit `voice` flag if cleaner). French description in the
  declaration style; `TOOL_TEXT` rows empty unless a probe shows leaking.
  Deliberate pins: parcours and révision declarations (one appended tool), `system_text_sha*`;
  `board_declarations.json` and realtime pins otherwise unchanged; discussion unchanged.
- [x] 2.4 Event `AnswerProposedEvent {exercise_id, answer, message_id, marker}` in
  `schemas/events.py`, `tool_events.event_of`, `entries_from_events` → `ToolEntry(name=
  "propose_answer", arguments={exercise_id, answer}, message_id=…)` (validator: only on that
  tool); `replay` answers the same short confirmation; `shown` returns the fields for the read
  view. Reports naming `propose_answer` refused (`reported_problem`).
  Tests: event ↔ entry round trip, replay, read view, report refusal, voice refusal.

  Verification: full suites run by Claude, 30.11.2026: backend 6521 passed, 15 skipped; frontend 1889 passed. Approved by the owner.

## Phase 3 — Submission with `source: "chat"`

**Goal:** a confirmed candidate is checked and recorded like a card answer.
**Verify:** `uv run pytest tests/integration/test_answers_route.py tests/integration/test_migrations*.py -q`.

- [x] 3.1 Migration 0017: `answer_submissions.source` check adds `'chat'`; nullable
  `message_id` (≤ 64). Downgrade deletes `chat` submissions before restoring the old check.
  Upgrade and downgrade tests.
- [x] 3.2 `SubmitAnswerRequest.source: card | choice | chat`, `message_id` required iff `chat`
  (422 otherwise); idempotency compares `message_id` too; `SubmissionEntry.message_id`;
  `voice` still 422.
- [x] 3.3 `history.submission_text`: a `chat` submission names its origin in the course
  language (de « … (im Chat geschrieben, bestätigt) »); card and choice text byte-identical.
  023b: a révision `chat` submission records `exercise_results` like a card.
  Tests: chat submission parcours and révision, missing/extra `message_id`, idempotent retry,
  conflicting retry, ineligible exercise, result row in révision, next-turn model input in four
  languages.

  Verification: full suites run by Claude, 30.11.2026: backend 6556 passed, 15 skipped; docker smoke passed. Approved by the owner.

## Phase 4 — Tutor prompts

**Goal:** Célestin proposes instead of judging a chat answer to a bound card.
**Verify:** pins diff read; `scripts/probe.py --checker` has a chat scenario (run in phase 6).

- [x] 4.1 `tutor.<lang>.md` (4): when the student answers a checkable card in chat, call
  `propose_answer` with the card's exercise id and the answer exactly as written (only the answer
  part), say no verdict, end the turn; the student confirms with the button. Never propose for an
  unbound card or a non-answer.
- [x] 4.2 `modes/revision.<lang>.md`: after a confirmed chat submission, as after a card: show the
  course's wording and ask for the self-assessment. Deliberate `system_text_sha*` changes.
- [x] 4.3 `scripts/probe.py --checker`: one chat-answer scenario per language (pass: proposes
  with a verbatim answer, gives no verdict; after confirmation the §14.3 criteria apply).
  Not in pytest.

  Verification: full suites run by Claude, 30.11.2026: backend 6558 passed, 15 skipped. 12 system_text_sha* pins changed deliberately; board and realtime pins unchanged. The real-model checker probe runs in phase 6. Approved by the owner.

## Phase 5 — Frontend: confirmation chip

**Goal:** the student sees the proposal under their message, can correct answer and exercise, and
confirms. **Verify:** `npm test`; Playwright stub test: chat answer → chip → confirm → verdict on
the card → tutor turn.

- [x] 5.1 `types.ts`: `AnswerProposedEvent`, entry fields. Reducer (`use-tutor-session.ts`):
  `answer.proposed` attaches a pending proposal to the turn's learner message; `turn.stored` with
  the matching `message_id` makes it confirmable; a failed store leaves it disabled;
  `sessionFromEntries` replays proposals; a `chat` submission marks the first unused proposal for
  the same `message_id` and exercise as used, or the first unused proposal of that message when
  no exercise matches. Reducer tests.
- [x] 5.2 `AnswerProposal` component under the learner message (parcours and révision): editable
  answer (prefilled, 1–200), exercise selector of the session's eligible bound cards (default: the
  proposed one, labelled by ref or variant statement), « Prüfen »; submit → `POST /api/answers`
  `source: "chat"` → existing verdict flow and follow-up tutor turn. Disabled while a turn runs;
  the card's verdict line stays authoritative. Keyboard and screen-reader labels.
- [x] 5.3 Catalog keys (four languages): chip label, field label, selector label, button,
  « geprüft », unavailable. Copy tests per language.
- [x] 5.4 Tests: activation only by `turn.stored`/eligibility; corrected answer and exercise
  posted; 409 `exercise_unavailable` shown; reload replay; révision page; no chip in discussion
  or voice.

  Verification: full suites run by Claude, 30.11.2026: frontend 1908 passed; Playwright checker 8 passed; backend 6557 passed, 15 skipped, 1 failed (pre-existing clock flake, fixed in phase 6). Approved by the owner.

## Phase 6 — Documentation, release checks, owner walkthrough

**Goal:** 023c complete. **Verify:** below.

- [x] 6.1 `documentation/answer-checker.md` (chat candidates, `source: "chat"`),
  `documentation/tutor-turn-pipeline.md` (`answer.proposed`, `turn.stored.message_id`),
  `documentation/revision.md` if needed; `specs/index.md`: 023c implemented.
- [x] 6.2 Full suites, migration tests, Playwright, `docker build` + `docker/smoke.sh`.
  Verification by Claude on 6a9f05d, 01.12.2026: backend 6568 passed, 15 skipped; frontend unchanged since 6fff44d (1908 passed); Playwright 8 passed; docker build and smoke passed.
- [x] 6.3 Owner walkthrough (real model, German course, image built by Claude): in a parcours
  and in a révision the student types an answer to a bound card in chat (once in a sentence,
  once with a wrong exercise chosen and corrected), confirms, sees the verdict on the card;
  `probe.py --checker` chat scenario in four languages. Record the outcome here.
  01.12.2026: owner walkthrough did not pass: after a card submission, the model attempted a
  chat proposal and claimed a transfer failure. Chat proposals themselves worked in parcours and
  révision. The correction needs a new image and another owner walkthrough.

  01.12.2026, after 6a9f05d: walkthrough by Claude with gpt-6.1-sol on image celestin:test-023c2 passed. In parcours, a chat answer in a sentence was proposed, confirmed and checked, a wrong exercise was chosen and corrected, and after a reload the proposals showed as checked. In révision, a wrong chat answer gave a hint without the solution. A sentence submitted on the card followed by correct card answers produced no propose_answer and no claimed transfer failure. The owner ran probe --checker in de, fr, en and nl: all passed, and the human review of the turns found no issue.

## Deviations

- Phase 6 fixes an existing test clock flake outside the plan: the German and Dutch input-wall
  tests import the shared autouse `fixed_clock` fixture so comparisons cannot cross a minute.

- Phase 3 changes the SQLite Alembic environment for all migrations: foreign keys are disabled
  during batch rebuilds, then checked inside a transaction against the pre-existing violations.
  New violations abort and roll back the migration; enforcement is restored afterward.

- D28 describes ending after a proposal as tutor behaviour. The server enforces the stricter
  rule: after all calls in a model round have run, a successful proposal ends the turn without
  another model round. This intentionally preserves multiple proposals in the same round.

- Phase 5 adds a server-owned `exercise_ref` to newly bound material cards and their read view,
  so the selector can label them by reference. Older cards fall back to their displayed statement;
  the field is stripped from reported cards and model input.
