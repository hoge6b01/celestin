# Spec 023 — Answer checker: tasks (stage 023b)

Plan for **stage 023b only**: requirements R5 (révision record per exercise, review labels), design
§3.16, D10, D19, and the révision binding deferred from 023a (`tasks.md`, Deviations, phase 4).
023a is complete (`tasks.md`). 023c (chat candidates) gets its own plan later.
Branch: `feature/023-answer-checker`. Status: **plan approved by the owner (28.11.2026), D20–D24 accepted; 023b abgeschlossen, Owner-Abnahme 29.11.2026**.

Rules for every phase (as 023a):
- Backend `cd backend && uv run pytest -q`, frontend `npm run typecheck && npm run lint && npm test`
  green at each phase end. Outputs not touched by a task stay byte-identical; every pin change is
  deliberate and its diff read.
- Every per-language table gets `fr`, `en`, `nl`, `de` rows (`by_language`); new catalog keys in
  all four `messages/*.json`.
- Nothing logs an answer, a key, a label's words or material text.
- The key never leaves the server (D1): not in a result row's API form, the Bilan or the state
  message.

## Decisions this plan proposes (owner approval with the plan)

Design §10 leaves these to the 023b plan. Phase 0 writes them into `design.md` §3.16 and
`decisions.md` §15.

| | Decision |
| --- | --- |
| D20 | **Révision binding.** `CheckSpec` gains `chapter` (the chapter's number in the révision, as `record_result` takes it) and `section` (a section id). In révision: a pack ref binds in the named chapter (section = the one section covering the ref, or the named one if it covers it); a variant task needs `chapter` and `section` unless the scope has exactly one section. Without `chapter`, a ref binds only if exactly one chapter has it (023a behaviour). In parcours both fields are ignored. Reason: every pack numbers its exercises from 6.1.1, so in a révision over two or more chapters 023a binds no pack exercise at all, and without a binding there is nothing to record. |
| D21 | **Label syntax.** A line in the exercise block, after the heading and before the key lines: `**Wiederholung:** <the material's own mark>` (fr `Rappel`, en `Review`, nl `Herhaling`), e.g. `**Wiederholung:** Kannst du das noch?`. Text 1–60 chars, required (no label without the material's words: nothing inferred). One label per exercise (`#### x.y.z`), inherited by its parts. Not part of the statement shown on a card. |
| D22 | **Label override.** Table `exercise_label_overrides` (user, course, chapter, content version, exercise ref, `review` bool, created_at; unique per user, chapter, version, ref). Belongs to one content version: a pack change leaves it behind (reads at the current version, as `revision_results`). A progress reset keeps it. Clearing it returns to the material's label. Cascades on user, course, chapter. Only pack refs (not variants) can be labelled. |
| D23 | **Result lifecycle.** `exercise_results` mirrors `revision_results`: content version stored, reads at the current version, cascades on user, course, chapter, `SET NULL` on conversation, `CASCADE` on its submission. Inserted only in `store_submission`'s transaction, only for a révision presentation with a `RECORDABLE` verdict. No backfill. |
| D24 | **What is shown.** Per section, the latest result per exercise (pack ref, or variant task text), newest first, at most 5 per section in the state message and all in the Bilan; review-labelled ones in their own group. The state message names the verdict word, source and date, never the answer or the key. |

## Phase 0 — Decisions into the spec

**Goal:** design and decisions describe D20–D24. **Verify:** owner reads the diff.

- [x] 0.1 `design.md`: §3.9 révision binding (D20), §3.16 rewritten with D21–D24, §4 data models
  (`CheckSpec.chapter/section`, `exercise_results`, `exercise_label_overrides`, `PackIndex.labels`),
  §10 « 023b: decided, see §3.16 ». `decisions.md` §15: D20–D24 with the reasons above.
- [x] 0.2 `requirements.md` R5: add « a pack exercise in a révision over several chapters can be
  bound » (R5.1 needs it); nothing else changes.

## Phase 1 — Binding in a révision over several chapters

**Goal:** in a two-chapter révision a pack exercise and a variant are checkable.
**Verify:** `uv run pytest tests/unit/test_bind.py tests/integration/test_answer_presentations.py -q`;
a stub-provider révision over two chapters binds `check {chapter: 2, exercise: "6.1.2 b)"}`.

- [x] 1.1 `domain/board.py` `CheckSpec`: optional `chapter` (int ≥ 1) and `section` (str ≤ 40),
  descriptions in the French declaration style. Deliberate pin change of
  `board_declarations.json`; realtime declarations unchanged apart from the same fields.
  Tests: declaration pin, old stored cards without the fields still read.
- [x] 1.2 `services/tools/bind.py` révision branch per D20; parcours ignores both fields.
  Refusal output for `key` lists available refs per chapter (« Kapitel 2: 6.1.1, 6.1.2 a) »)
  in the course language; new reasons only if needed (`chapter`: no such chapter number;
  `section`: section not in that chapter or not covering the ref), each with four language rows.
  Tests (`test_bind.py`): same ref in two chapters → unbound without `chapter`, bound with it;
  wrong chapter number; section not covering the ref; variant with/without chapter+section;
  one-section scope unchanged; parcours with the fields unchanged.
- [x] 1.3 `prompts/modes/revision.<lang>.md` (4): name `chapter` (and `section` for a variant) in
  `check`. Deliberate `system_text_sha*` pin changes for révision only.
- [x] 1.4 Integration: two-chapter révision (fixture packs with colliding refs) → presentation with
  the right chapter, section, version; submission works.

Verification: focused binding and presentation tests passed (46); backend suite: 6386 passed,
15 skipped; frontend typecheck, lint and tests passed (1880 tests). The backend suite ran with four
workers outside the sandbox; sandboxed asynchronous tests hung.

## Phase 2 — Review labels in the pack

**Goal:** a labelled exercise is indexed with the material's words; authoring keeps labels.
**Verify:** `uv run pytest tests/unit/test_pack_keys.py -q`; a pack with
`**Wiederholung:** Kannst du das noch?` shows the label in `PackIndex.labels`.

- [x] 2.1 `domain/answers/keys.py`: `LABEL_WORD = by_language(fr="Rappel", en="Review",
  nl="Herhaling", de="Wiederholung")`; parse D21 lines into `labels: Mapping[str, str]`
  (exercise ref → words); the label line is a stop line for `exercise_statement` (never in a
  card's statement). Issues (French message + code, catalog rows in four languages): label
  outside an exercise block, empty or > 60 chars, two labels in one exercise. Tests: parse,
  inheritance by parts, statement without the label line, each issue.
- [x] 2.2 `PackIndex.labels`; `CurriculumCache` parses labels with the keys (one parse per chapter
  and content version); `LessonChapter.labels`, `RevisionChapter.labels`. Tests: cache hit,
  version change.
- [x] 2.3 Authoring: `prompts/authoring/pack.<lang>.md` (4) turn « keep explicitly marked review
  exercises » into the D21 line with one example; the §6 comment of the 16 templates gains the
  example. Repair: a label issue is repaired like a key issue; a left-over one drops the line (no
  §7 item: a lost label hides nothing). Deliberate pin changes for authoring prompts only.
  Tests: authoring pins, repair drops an invalid label.
- [x] 2.4 Pack editor (`PUT …/pack`): label issues are `422 content_invalid`. Test.

Verification: backend suite 6408 passed, 15 skipped (four workers outside the sandbox); the
additional German PackIndex example passed. Frontend typecheck, lint and 1880 tests passed outside
the sandbox.

## Phase 3 — Storage: results and overrides

**Goal:** a révision submission with a recordable verdict writes one `exercise_results` row;
overrides can be set and cleared. **Verify:** `uv run pytest tests/unit/test_migrations.py
tests/integration/test_answers_route.py tests/integration/test_revision_ledger.py -q`.

- [x] 3.1 Migration `0016_exercise_results`: `exercise_results` (id, submission_id unique FK
  `answer_submissions` CASCADE, user_id, course_id, chapter_id CASCADE, section_id, conversation_id
  SET NULL, exercise_ref nullable, task JSON nullable, kind, verdict with a check constraint on
  `RECORDABLE`, basis, content_version, created_at; index user+course) and
  `exercise_label_overrides` (D22). Models in `db/models.py`. Tests: fresh, upgrade from 0015
  with data, downgrade to 0015; constraints.
- [x] 3.2 `store_submission`: in the same transaction, insert the result when the live
  conversation is a révision and the verdict is `RECORDABLE`; ref or task from the presentation's
  binding, section and version from the presentation. Tests: révision correct/incorrect/precision
  → one row; `unreadable`/`undecided`/`form_unchecked` → none; parcours → none; idempotent retry
  → no second row; `revision_full` and `conversation_busy` → none; `revision_results` untouched
  (R5.2).
- [x] 3.3 Repository reads: latest result per (chapter, section, exercise) at current versions
  (one query, as `revision_results.latest`); overrides at current versions; set/clear override
  (upsert on the unique key). Tests: version filter, latest wins, cascade on chapter and account
  deletion, conversation deletion keeps results.

Verification: backend suite 6430 passed, 15 skipped; the added concurrent, HTTP-preservation,
progress-reset and variant-identity tests passed separately. Frontend typecheck, lint and 1880
tests passed. Suites ran outside the sandbox because asynchronous processes hang inside it.

## Phase 4 — The state message reads the record

**Goal:** Célestin's révision state names the checked exercises per section, review ones apart.
**Verify:** `uv run pytest tests/unit/test_revision_rendering.py -q`; the German state message of
a fixture reads naturally (owner reads one example).

- [x] 4.1 `RevisionScope.checked` (per chapter and section, D24 order and cap) and the effective
  label (override, else material), built in `RevisionService._open`.
- [x] 4.2 `curriculum_render.revision_state`: after « Letzte Einschätzungen », a line per chapter
  « Geprüfte Aufgaben: 6.1.2 b) stimmt (Material, 28. November); … » and « Wiederholung: … »,
  verdict and source words from a new `by_language` table (four rows). A révision with no
  results renders byte-identically to today. Tests: four languages, cap, review group, no answer
  or key text, empty case identical.
- [x] 4.3 `modes/revision.<lang>.md` (4): one sentence: checked exercises are what the code saw,
  the self-assessment is still the student's (R5.4); a review exercise says nothing about the
  current chapter's sections being mastered. Deliberate pins.

Verification: backend suite 6441 passed, 15 skipped; 94 focused revision and rendering tests
passed. Frontend typecheck, lint and 1880 tests passed. Empty states compared byte-for-byte
with the previous renderer in all four languages. An initial concurrent full run hit one
time-budgeted backend failure and two frontend timing failures; all passed when rerun without
competing suites. Suites ran outside the sandbox.

## Phase 5 — API and Bilan

**Goal:** the student sees checked exercises in the « Rückblick » and can correct a label.
**Verify:** frontend suites; Playwright: two-chapter révision on the stub provider, a card
submission, the Rückblick lists it with verdict, source and date; mark it as review and back.

- [x] 5.1 `schemas/revision.py`: `RevisionView.checked: list[CheckedExerciseDTO]` (chapter_id,
  section_id, exercise_ref | null, task_text | null, verdict, basis, review: bool,
  review_source: `material` | `student` | null, at). Route `PUT /api/courses/{c}/revision/labels`
  `{chapter_id, exercise, review: bool | null}` (null clears the override); 404 foreign/unknown,
  422 unknown ref or variant, `require_roles`. Tests: endpoint, ownership, view contents.
- [x] 5.2 `types.ts`, `lib/tutor/revision.ts`: the new DTOs; the révision view is refetched after a
  submission response so the Rückblick is current. Tests.
- [x] 5.3 `revision-bilan.tsx`: per section under the self-assessment, « Geprüfte Aufgaben »
  (ref or variant, verdict with the card's colour and icon, source, date) and a separate
  « Wiederholung » group; per pack exercise a button to mark or unmark it as review, and « wie im
  Material » when overridden. Lead text: self-assessments and checked exercises are told apart.
  Catalog keys ×4. Tests: rendering, button calls, keyboard and screen-reader names.
- [x] 5.4 Playwright (`e2e/checker.spec.ts` or `e2e/revision-record.spec.ts`) as in Verify.

Verification: backend suite 6453 passed, 15 skipped; frontend typecheck, lint and 1881 tests
passed; all seven Playwright tests passed, including the two-chapter review-label flow and
keyboard activation. Tests ran outside the sandbox.

## Phase 6 — Documentation and release check

**Goal:** 023b documented and shipped locally. **Verify:** owner walkthrough on a Docker image.

- [x] 6.1 `documentation/answer-checker.md`, `documentation/revision.md`: binding in révision,
  labels, record, Bilan; `documentation/index.md` if a file is added. `specs/index.md`: 023b
  implemented.
- [x] 6.2 Full suites, migration tests, Playwright, `docker build` + `docker/smoke.sh`.
- [x] 6.3 Owner walkthrough (29.11.2026): Claude, on the owner's behalf, tested image
  `celestin:test-023b` at `2c58fc6` with `gpt-6.1-sol` and a German course with two
  chapters sharing exercise numbers. All steps passed: 6.1.1 bound using chapter and returned
  correct/material; a computed variant bound after two uncomputable attempts; the Bilan showed
  both and material-labelled 6.1.3 b) under review; mark and « as in material » worked; the next
  révision's opening named the checked exercises.

Verification: backend suite 6456 passed, 15 skipped; migration tests 20 passed; frontend typecheck,
lint (30 warnings) and 1885 tests passed; Playwright 7 passed. `docker build` of the local
`celestin:023b-phase6` image succeeded and `docker/smoke.sh` passed on a free port after the default
port 18080 was found occupied. The owner-reported real-model walkthrough passed on 29.11.2026.

## Deviations

- Phase 2: D21 requires the label before key lines; an additional localized `pack.label_position`
  issue enforces that order, alongside the three planned issue types.
- Phase 2: no authoring prompt or template hash pins existed to regenerate. Added a 20-entry
  authoring prefix pin and a test covering each of the four prompts and 16 templates.

- Phase 3: an additional database check requires exactly one of `exercise_ref` and `task`,
  enforcing the planned exercise identity; an index on override owner and course supports reads.

- Phase 5: D22 corrections now apply per exercise heading, including all parts, rather than per
  part reference; the owner requested this clarification (`decisions.md` §16). Four new checked
  state pins cover the newly specified quotation and grouping format.

- Phase 6: the requested four-language Bilan introduction and exercise controls are recorded in
  `decisions.md` §17; the French state pin changes for the requested spacing. Label validation
  now uses a versioned heading-only cache, without reparsing keys; this replaces the phase-5 `index_pack` validation at the owner's request.

- Owner walkthrough, 29.11.2026: subquestions requiring two answers (for example, a part asking
  for two quantities with different units; Lambacher Schweizer, p. 28, example 1) cannot be
  represented by the current key grammar. Authoring dropped four such keys as invalid. This is a
  candidate for a later stage; it is not fixed in 023b.

- After owner acceptance: a unit on an answer to a unitless key is reported as `unit_differs`
  only after its numeric value matches; wrong values remain `incorrect`, and precision or
  inconclusive outcomes are preserved. The Bilan quotes variant text in the interface language.
  Verification: backend suite 6484 passed, 15 skipped, plus the new computed-variant API test;
  frontend typecheck, lint (30 warnings) and 1889 tests passed; Playwright 7 passed.
