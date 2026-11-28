# Spec 023 — Answer checker: tasks (stage 023a)

Plan for **stage 023a only** (requirements R1–R4, design §§3.1–3.15 parts marked 023a). Stage 023b
(révision record, labels) is planned in `tasks-023b.md`; 023c (chat candidates) gets its own plan
later (design §10). Branch: `feature/023-answer-checker` (already contains spec 021's code and the shared
workflow). Status: **023a in progress — plan approved by the owner**.

Rules for every phase:
- Backend `cd backend && uv run pytest -q`, frontend `npm run typecheck && npm run lint && npm test`
  green at each phase end. French, English and Dutch outputs not touched by a task stay
  byte-identical; every pin change is deliberate and its diff read.
- Every per-language table gets `fr`, `en`, `nl`, `de` rows (`by_language`); new catalog keys in
  all four `messages/*.json`.
- Nothing logs an answer, a key or material text.

## Phase 0 — Groundwork without behaviour change (complete)

**Goal:** shared readers and an exact parse mode exist; nothing visible changes.
**Verify:** full suites green; `git diff` shows no pin, golden or declaration change.

- [x] 0.1 Move `NUMBER`, `_decimal_comma`, `_thousands_comma`, `_german_number`, `INTERVAL`,
  `COORDS` and their patterns from `services/tools/figures.py` to `app/domain/notation.py`;
  `figures.py`, `plots.py` import them. Tests: existing rule tests and `test_notation_cases.py`
  unchanged and green.
- [x] 0.2 `domain/expression.py`: `parse(…, exact=False)`; exact mode keeps number lexemes in `num`
  nodes, accepts `:`/`÷` as division, `√(…)` and `π`. Default mode byte-identical. Tests:
  `test_expression_exact.py` (lexemes kept, `1,5x` in comma languages, `√`, `π`, `:`); existing
  `expression_cases.json` tests unchanged.

## Phase 1 — Exact values and the checker for non-algebraic kinds (complete)

**Goal:** `check()` settles `number`, `set`, `interval`, `point`, `word`, `choice`, `mapping` in four
languages. **Verify:** `uv run pytest tests/unit/test_answer_cases.py -q`; the case table reads as
a list of examples a teacher would agree with.

- [x] 1.1 `domain/answers/kinds.py`: dataclasses of design 3.2, `RECORDABLE`. Test: construction and
  normalisation (`Surd` with b = 0 → `Fraction`).
- [x] 1.2 `domain/answers/exact.py`: `Surd` (a + b√c, square-free c) and `PiLinear` arithmetic needed
  by readers and comparison (+, −, × rational, exact equality, ordering of surds by squaring with
  signs). Tests: `test_exact_numbers.py`.
- [x] 1.3 `domain/answers/units.py`: `UNITS` (design 3.4), exact conversion. Tests: `test_units.py`
  (`90 km/h` = `25 m/s`, `125 ct` = `1,25 €`, `°C` only to itself, unknown units).
- [x] 1.4 `domain/answers/readers.py`: readers of design 3.3 except expression; `APPROX_WORDS`,
  `SET_SEPARATOR`, `JOINERS`, `NO_SOLUTION`, `TRUE_FALSE` per language; space grouping only for
  three-digit groups. Tests: `test_answer_readers.py` (each form of the table per language,
  `2 1/4` mixed not 21/4, `0,1̄` = 1/9, `x₁ = −1,5, x₂ = 0,5`, garbage → `None`).
- [x] 1.5 `domain/answers/check.py` for the seven kinds: rules (D11, incl. negative `round`, vague
  rounding → `undecided`), forms (D13 number forms), `remainder`, `unit_differs`. Tests:
  `tests/fixtures/answer_cases.json` + `test_answer_cases.py` (per kind × language; expected values
  computed by hand), fuzz test (never raises).

## Phase 2 — Algebra: expressions and computed tasks (complete)

**Goal:** proven expression equivalence and complete, certified solutions for variants and key
tasks. **Verify:** `uv run pytest tests/unit/test_algebra.py tests/unit/test_variants.py -q`.

- [x] 2.1 `domain/answers/algebra.py`: `Polynomial` over `Fraction`, `GuardedRational` from the
  exact AST (guards of every division and negative power kept), limits of design 3.6 →
  `undecided`. Tests: `x/x` vs `1` keeps the guard; identically zero divisor; caps.
- [x] 2.2 Square-free part, exact gcd, Sturm sequences, root counting and isolation; rational root
  theorem; quadratic factors as surds; multiplicities kept. Tests: degrees 1–4, repeated roots,
  close roots (`(x−1)(x−1.0001)`), no real root, count before/after isolation.
- [x] 2.3 Domain equality (exclusion sets proven equal) and stated-domain annotations
  (`DOMAIN_WORDS`, `D = ℝ \ {…}`) that only intersect. Tests: `(x²−1)/(x−1)` vs `x+1` → undecided,
  vs `x+1 für x ≠ 1` → correct; `x` vs `x(x²+1)/(x²+1)` → correct.
- [x] 2.4 Certified rounding of isolated roots and π forms (bounds of design 3.6), exact tie at the
  boundary. Tests: ties, near-ties, `πr²` rounding, limit exhaustion → undecided.
- [x] 2.5 `check()` for `expression` (domain then value, `form_unchecked`) and certified rounding for
  irrational number keys/answers; extend `answer_cases.json`.
- [x] 2.6 `domain/answers/variants.py`: `Evaluate`, `Solve`, `task_key`, `task_statement` per language
  (design 3.7), every `NotCheckable` reason. Tests: `test_variants.py` (polynomial, denominator with
  excluded root, `x^n = c` exact/approximate, inequalities with exact sign tests, statements per
  language).

## Phase 3 — Keys in the pack and authoring (complete)

**Goal:** packs carry validated key lines; the agent writes them; the pack view shows which
exercises are checkable. **Verify:** in the pack editor of a German chapter add
`**Schlüssel:** number 374` under an exercise → saved; `**Schlüssel:** number drei` → 422 with a
German message; the pack view shows « prüfbar ».

- [x] 3.1 `domain/answers/keys.py`: line grammar (design 3.8), `KEY_LABEL`, `ANSWER_LABEL`,
  `MEASURE_WORDS` per language, `pack_keys`, `exercise_statement` (stem + one sub-item, never an
  answer or key line, `None` on figure marks or measuring operators). Tests: `test_pack_keys.py`
  per language.
- [x] 3.2 Task recomputation → `agrees` / `needs_review` / inconclusive (= `material`). Tests in
  `test_pack_keys.py`.
- [x] 3.3 `index_pack` returns key issues (`pack.key_*` codes, catalog in four languages,
  `render_issue`); `PackIndex.keys`. Tests: `test_pack.py`, `test_issue_messages.py`.
- [x] 3.4 `CurriculumCache`: `LessonChapter.keys`, `RevisionChapter.keys` per (chapter, content
  version). `GET …/pack` gains `keys: [{ref, status}]`. Tests: cache and route tests.
- [x] 3.5 Templates (4 subjects × 4 languages) and `prompts/authoring/pack.<lang>.md`: key rule,
  rules only as requirements §1.3, tasks in two forms, textbook references, appendix solutions,
  answer pools, figure marks, explicit review labels kept. Tests: `test_prompt_files_languages`
  skeleton parity; authoring prompt pins regenerated.
- [x] 3.6 Runner: left-over key issues → drop lines + `DROPPED_KEY[lang]` §7 item; `authoring_stage`
  logs `keys`, `keys_dropped`, `keys_needs_review`. Tests: fake completion with good, bad,
  unrepairable and disagreeing keys.
- [x] 3.7 Frontend pack view: « prüfbar » / « Lösung prüfen » badges from `keys`; catalog keys.
  Test: component test per state.

## Phase 4 — Bound cards, presentations and `turn.stored` (complete)

**Goal:** Célestin can put a checkable exercise on the board; it is stored with the turn and
announced as eligible. **Verify:** a scripted (fake-provider) parcours turn with a bound card
streams `turn.stored {exercise_ids: [id]}`; the séance read endpoint returns the card with
`eligible: true`; a failed store streams no `turn.stored`.

- [x] 4.1 Card models: `check: CheckSpec | None` on `ExerciseCard` and `CheckQuestionCard`;
  `CheckQuestionCard` declaration without `correct_option_id`/`feedback`; a lenient reading model
  for stored and reported cards that drops legacy and server-set fields. Regenerate
  `board_declarations.json` (diff: only these changes). Tests: board model tests, declaration pin,
  old stored card JSON still loads.
- [x] 4.2 Migration `0015_answer_checker`: `exercise_presentations` and `answer_submissions`
  (design 3.10, 3.11), constraints, cascades, indexes. Tests: migration up/down, constraints,
  cascades on user/course/chapter deletion.
- [x] 4.3 `services/tools/bind.py`: binding rules of design 3.9 (pack and variant, statement
  replaced or generated, unbound reasons in the course language, `needs_review` notice without
  field); `display_board` calls it; voice path ignores `check`. Tests: `test_bind.py`.
- [x] 4.4 Stores: `conversations.store_seance(…, presentations=)` and `conversations.append(…,
  presentations=)` write presentations in the turn's transaction; `seance/report` never creates one.
  Tests: repository tests (rollback writes nothing), report strips `exercise_id`.
- [x] 4.5 `turn.stored` event: store hooks return stored presentation ids; `stream_turn` sends
  `turn.stored {exercise_ids, message_id: null}` after a successful `on_complete`, none after a
  failure; a révision run capped by the same turn lists none. Tests: `test_sse.py` cases,
  golden SSE transcripts extended deliberately.
- [x] 4.6 Eligibility service (design 3.10) and per-card `eligible`/reason on the séance and
  révision read endpoints. Tests: rollover, return to section, content change, reset, closed
  révision, foreign user.

## Phase 5 — Submissions (complete)

**Goal:** a submitted answer is checked at once, stored with a transcript entry, and Célestin
reacts on the next turn. **Verify:** with the fake provider: submit `374` to a bound card →
response `correct`/`material`; resubmit the same request id → same response, one row; the next
turn's model input contains the submission line in German.

- [x] 5.1 `services/answers.py` + `POST /api/answers` (design 3.11): resolve and authorise,
  idempotency on `(user_id, request_id)`, `check()` in a worker with its time limit, one transaction
  (submission + `submission` transcript entry under the optimistic guard), error codes of design §5,
  `voice` → 422. Tests: `test_answers_route.py`, `test_route_guards.py`.
- [x] 5.2 `submission` entry: schema, `history.to_provider_input` rendering per course language
  (verdict and basis words, never a key), notebook and séance reads include it. Tests:
  `test_model_input_wall*.py`, `test_language_is_passed.py`, history rendering goldens.
- [x] 5.3 Message-less turn after a submission: `seances.open_turn` and the révision turn accept
  `message: null` when the last stored entry is a submission. Tests: chat and révision route tests.
- [x] 5.4 Logs `answer_checked`, `answer_refused`, `exercise_bound`, `exercise_unbound`,
  `turn_stored` (ids and codes only). Tests: log assertions without content.

## Phase 6 — Frontend (complete; browser verification passed)

**Goal:** the student answers in the card, sees the verdict with its source, and no choice card
shows an unverified verdict anywhere. **Verify:** in the browser (fake or real provider) a bound
card's field is disabled while streaming and enabled after `turn.stored`; submitting shows
« Stimmt mit der Lösung in deinem Material überein »; reload keeps it; an old discussion's choice
card shows the pick without colour.

- [x] 6.1 `types.ts`: `Verdict`, `Basis`, submission request/response, `turn.stored`, card fields
  `exercise_id`, `status`, `eligible`; `CheckQuestionCard` without legacy fields. Typecheck.
- [x] 6.2 Reducer (`use-tutor-session.ts`): `turn.stored` enables fields; submission response sets
  the verdict of the card with that `exercise_id` on any board of the séance; `sessionFromEntries`
  replays submission entries. Tests: reducer live and replay, verdict on a non-latest board.
- [x] 6.3 `ExerciseBoard`: answer field, submit (request id per attempt, retry on 409 busy), then a
  message-less tutor turn; verdict line by verdict × basis, `needs_review`, `undecided`,
  « Wiederholung voll », expected-form example. Tests: component tests, keyboard and screen reader.
- [x] 6.4 `CheckQuestionBoard` in every mode (lesson, discussion, révision, notebook): unbound pick
  uncoloured without feedback; bound pick submits `source: "choice"` and shows the checker's
  verdict; old cards with `correct_option_id` stay uncoloured. Tests: per mode, old card.
- [x] 6.5 Catalog keys in `fr`, `en`, `nl`, `de` for every new text; language sweeps green.
- [x] 6.6 Follow-up: submissions wait for a stopped turn's report; failed or stopped turns mark
  unconfirmed cards unavailable. Tests: session hook and reducer.
- [x] 6.7 Follow-up: distinguish a closed revision from a full one in four languages; avoid
  repeating the material source for a correct answer. Tests: card and verdict rendering.
- [x] 6.8 Follow-up: remove Markdown emphasis from material statements, compare a unitless
  answer in the key's unit, and display variant expressions in course notation. Tests: all four
  languages, choice statements and unit comparisons.

## Phase 6b — Testwerkzeuge

**Goal:** Reproduzierbare Browserprüfungen und ein lokaler Modelllauf für den Answer Checker, ausschließlich mit erfundenem Material.

- [x] 6b.1 OpenAI-kompatibler Stub mit Streaming, Werkzeugaufrufen und Abschlussantwort nach Werkzeugresultaten; ein Parcours beginnt mit `start_section`.
- [x] 6b.2 Isolierte E2E-Umgebung mit temporärer migrierter SQLite-Datenbank, deutschem synthetischem Kapitel und alter Auswahlkarte in einer Diskussion.
- [x] 6b.3 Playwright spielt die verlangten Prüf-, Reload-, Stopp-, Heft-, Wiederholungs- und Altkartenszenarien über die Oberfläche durch; CI-Job ergänzen.
- [x] 6b.4 pytest-xdist nur übernehmen, wenn `-n auto` grün und messbar schneller als die serielle Suite ist; andernfalls die Abweichung festhalten.
- [x] 6b.5 Lokaler Modelllauf über `TutorService`, reale Prompts und Werkzeuge: gebundene Materialaufgabe und keine Lösungsweitergabe vor richtiger Abgabe.

## Phase 7 — Tutor prompts and probes

**Goal:** Célestin binds keyed exercises and speaks verdicts only from submission entries.
**Verify:** prompt diffs read; `scripts/probe.py --checker` runs against the fake provider in its
unit test. The owner reviews all four paid real-model runs against the criteria in §14.3.

- [x] 7.1 `tutor.<lang>.md` (4): the « no mechanical correction » paragraph becomes the checker rule
  (design 3.12); `modes/parcours.<lang>.md` and `modes/revision.<lang>.md` one line each. Regenerate
  `system_text_sha*` pins deliberately. Tests: `test_prompt_files_languages`, prompt service tests.
- [x] 7.2 `scripts/probe.py --checker` per language: bind a keyed exercise, submit, and check
  for early solution leaks and repeated cards; fake-provider tests cover the flow. The owner reviews
  every post-submission turn by hand for the verdict direction, its source, no independent verdict,
  and no repeated card. All four languages must pass (`decisions.md` §14.3); no automatic semantic
  judge is required. Accepted 27.11.2026: gpt-6.1-sol, fr/en/nl/de and
  `evals/check_exercise.py`; all passed by the owner's manual review.

## Phase 8 — Documentation and release check

**Goal:** the documentation is true and the status honest. **Verify:** on 28.11.2026 the owner
ran the image on a copy of the owner's data with four pages of real textbook material and
`gpt-6.1-sol`. The run found the reference-format, required-unit and interleaved-subquestion
issues, since fixed. The owner then verified binding, `incorrect`, `form_differs` with the
required-unit message, and `correct`, each with the material source; reload and the notebook were
also checked. A computed source was not demonstrated with real material: unit conversions are
not a computable variant in 023a and are a candidate for later. The model sometimes repeated the
same exercise when cards were unbound.

- [x] 8.1 `documentation/answer-checker.md` (new) + `documentation/index.md`; update
  `documentation/chapters.md`, `authoring.md`, `tutor-turn-pipeline.md`, `seances.md`,
  `revision.md`, `course-language.md` where they change; `CLAUDE.md` architecture paragraph.
- [x] 8.2 Full suites, `docker build` and `docker/smoke.sh`; `git status` shows no unintended pin.
- [x] 8.3 `specs/index.md`: 023a implemented, 023b/023c planned later; record unrun real-model
  probes.
- [x] 8.4 Before the pull request, combine the unpublished migrations 0015–0017 into
  `0015_answer_checker` and adjust the migration tests (owner instruction).

## Deviations

Recorded here during implementation and reported to the owner at the end.

- Phase 6b verification: the synthetic browser environment reuses one temporary student and resets
  chapter progress between cases. Two consecutive full Playwright runs passed (6 tests each, about
  1.1 minutes per run). A Vite development opening sometimes starts twice; the tests explicitly
  start the section and wait for its stored state, and the revision test reloads after its initial
  stored opening. This existing race is not fixed by the test harness.
- Phase 6b counterchecks: replacing `_plain_emphasis` with an identity made the numeric browser
  test fail on visible `**`; disabling `refuseUnstoredCards` made the stop test fail on the
  immediately missing unavailable notice. Both mutations were reverted.
- Phase 6b: unbound legacy choice cards now display the existing translated unavailable notice;
  language-route assertions were updated to include its explicit UI locale.
- Phase 6b xdist comparison on the same suite: serial 6308 passed, 12 skipped in 343.35 s wall;
  `-n auto` 6308 passed, 12 skipped in 145.61 s wall. The final parallel suite, including two
  additional probe tests and running alongside frontend tests, passed 6310 tests with 12 skipped
  in 212.70 s wall.
- Phase 6b real-model probe was not run against a paid provider. Its opt-in and leak detection
  were tested with a fake model; its literal numeric leak scan cannot detect every paraphrase.

- Phase 6 follow-up, owner-approved: remove paired Markdown strong emphasis from cut exercise
  statements, use course notation in computed task statements, and compare an answer without a
  unit in the key's unit before reporting a missing unit. Incompatible explicit units still give
  `unit_differs`; matching or incorrect values follow the requested precedence.
- Phase 6 follow-up: a stopped or failed turn marks unconfirmed presentations unavailable;
  submissions wait for any pending stopped-turn report. Closed revisions have their own message,
  and the correct/material verdict does not repeat its source (owner instruction).
- Phase 6, design §3.15: verdict and basis are rendered as separate translated sentences rather
  than 24 combined catalog keys (except correct/material, which combines both); every verdict × basis combination remains available in all four
  languages. A `turn.stored` event does not say why an omitted revision presentation is unavailable,
  so its note says the revision is full or the exercise cannot be checked. Notebook reads retain
  card presentation ids solely to join stored submissions to cards; notebook cards remain read-only.
- Phase 6 browser verification passed by Claude with a database copy and a local stub provider:
  activation after `turn.stored`, verdicts, choice and variant cards, reload, stop followed by a
  correctly ordered submission, notebook, bound revision and legacy `correct_option_id` cards.
  No real model was used.
- Phase 5 follow-up: a reported stopped turn logs `seance_store_failed` only after the five-second
  busy retry expires, not for each retry.
- Phase 5 follow-up: a stopped parcours report and the next parcours or revision turn retry a
  busy conversation guard for up to five seconds; a disconnected stream releases its guard before
  waiting for provider cleanup. Migration `0017` adds a hard 15-minute lease deadline (six default
  provider request timeouts plus a three-minute margin), and existing leases keep at most their
  previous expiry. A revision filled by a submission stays live for the immediate message-less
  tutor reply, including retries after a failed turn; further new submissions are refused with
  `exercise_unavailable` / `revision_full` until it closes after the reply.
- Phase 5, design §§3.10–3.11: migration `0016` adds the nullable expected-form example to
  `answer_submissions`, so the same request returns the identical response even after content
  changes. It also adds renewable conversation turn leases: a submission cannot overtake a live
  tutor turn, the transcript guard is serialized across workers, and expired leases recover after
  a crash. The lease holds no answer, key or material; it is renewed every 30 seconds and expires
  after 120 seconds. The stored transcript entry also carries the optional example and exercise
  reference, so replay and course-language model input do not need a stale material key.
- Phase 5, design §3.11: when a submission itself fills a parcours séance, rollover is deferred
  until its immediate message-less tutor reply has been stored. This preserves that submission in
  the tutor's input, including after a failed tutor turn, without duplicating the transcript entry.
- Phase 5 deliberately extends `error_messages_fr.json` with the new `exercise_unavailable` and
  `request_conflict` errors; every previously pinned French message remains unchanged.

- Phase 3, design §3.8: statement cuts also stop before a procedure/method line, because it can
  expose a calculation; named parts retain their enclosing subquestion's statement. A unit-bearing
  key and a unit-free task with matching magnitudes stay `material` (dimensional agreement is
  unproven); differing magnitudes give `needs_review` as requested by the owner.
- Phase 3 browser verification passed on worktree build `f5e50e7` with a copied database: German
  save, refusal, reload, subquestion badges and the disagreement badge were checked by Claude.
- Phase 3, owner-approved safety addition: statement cuts recognize answer, method and key labels
  in common Markdown forms, including additional answer labels in all four languages; a label
  remaining inside the cut makes the statement unavailable. Keys outside the exercise section
  are ignored as possible legends, and bulleted key lines are handled consistently.
- Phase 3, design §3.14: key status metadata is added to the existing chapter `/content` read
  endpoint instead of introducing a separate pack-read route; it contains no checking data.
- Phase 3, design §3.8: `pack.key_figure` explicitly reports a key on an exercise requiring a
  figure or measurement; this is conservatively checked for the whole exercise.
- Phase 3, owner-approved follow-up: expression answers accept `f(x) =`, `g(x) =`, or `y =`;
  unknown names are unreadable. Even quartics are additionally solved via `u = x²` when the
  resulting `u` values are rational. French rounding to tens, hundreds and thousands uses the
  corresponding named place.

- Phase 4 deliberately updates the `board_declarations.json` pin: `check` is added to exercise
  and choice cards, and `correct_option_id` and `feedback` are removed from choice declarations.
  The clear-board declaration and all unrelated card definitions remain unchanged.
- Phase 4, design §3.9: révision has no current chapter/section in the approved `CheckSpec`.
  A material key is bound when its reference identifies exactly one chapter and section (including
  pack-section pools); a variant is bound when the scope has exactly one section. Ambiguous cases
  stay unbound, as D5 requires when a reliable binding cannot be established. Explicit binding of
  variants to a section in a larger révision is deferred to 023b, at the owner's direction.
- Phase 4 follow-up, design §§3.8–3.9: choice cards use the option identifiers as button text;
  their values must appear unambiguously with those identifiers in the material's statement.
  Option-per-line choice statements are kept whole; missing, duplicated or ambiguous options leave
  the card unbound. Model-written option text is never used on a bound card.
- Phase 4 follow-up, design §3.10: a pending presentation with no stored card is discarded and
  logged as `exercise_unbound` after a successful transaction; the rest of the turn is retained.
- Phase 4 logging: `section_completed` no longer logs `summary`, and `provider_failed` logs a
  bounded `code` instead of `detail`, because those free texts can contain answers or material.
  `turn_failed` and `turn_complete_hook_failed` log stack frames without exception messages or
  source lines, preserving diagnostics without logging their potentially sensitive text.

- Phase 2, owner-approved design addition: word answers and keys ignore one leading article in
  the course language and trailing sentence punctuation before comparison.
- Phase 2, owner-approved corrections: `%` must be present on both sides; required forms use
  the normalised answer; unsupported exact values are `undecided`; root products and surd
  quotients are exact; compound inequalities are read; an English set comma directly before
  three digits is ambiguous. The exact parser also reads superscript integer powers.

- Phase 1, owner-approved design addition: exact expressions accept an unparenthesized `√` on
  the next atom only; in German exact expressions a dot followed by exactly three digits is
  unreadable, while the number reader recognizes German grouping via public `THOUSANDS_DOT`.
  The plot parser's default behaviour is unchanged.
- Phase 1, design §3.2: `Exact` includes an explicit `Undefined` value to represent a material
  solution stated as “not defined” (design §3.3); it is never treated as a numeric value.
- Phase 1, design §3.2: `ExpressionKey.function` is temporarily typed as `object`; its
  `GuardedRational` type and expression checking are introduced in phase 2 (resolved).
- Phase 1, design §3.3: answer readers use `THOUSANDS_DOT` and exact lexemes rather than
  `NUMBER` (which returns a float), and parse complete point/interval answers separately from
  `COORDS`/`INTERVAL` (which are permissive label-leak detection patterns). This avoids losing
  precision or treating a partial label match as a complete learner answer.
- Phase 1, design §3.6: the 50 ms check budget is cooperative: arithmetic and comparisons
  periodically check the deadline and return `undecided` on exhaustion; a single non-interruptible
  operation cannot be preempted, so 50 ms is not a hard wall-clock guarantee.
- Phase 1 adds defensive limits for non-algebraic input: 1,000 characters, a radicand of at most
  10¹², and integer powers of magnitude at most 100; exceeding these gives `undecided`.

- Phase 0, design §3.1: `plots.py` does not import `INTERVAL` or `COORDS`. Its existing
  answer-leak guard uses broader, distinct patterns (including mixed symbolic and numerical
  coordinates); substituting the figure patterns would change that guard. The shared readers
  moved from `figures.py` without changing either tool's behaviour.

- Known pre-existing issues: the opening starts twice on remount (b9fe14c); two concurrent first turns can produce `progress_save_failed` (UNIQUE progress, missing upsert protection in `progress.save`). Tool descriptions were French for every course language; in the German model run this led to “Étape suivante”. Fixed in spec 021 (b79abf7, merged here): `TOOL_TEXT["de"]` gives `propose_next_step` a German description; English and Dutch are unmeasured.

- Phase 7: checker probes bind a synthetic material exercise and replay wrong and correct submissions in all four languages. The verdict-in-prose metric was subsequently decided by the owner in decisions §14.3; inspect every post-submission turn manually. The owner reported five real-model runs completing successfully, but all five repeated the card and the English and Dutch tutor responses sometimes omitted the source; acceptance remained pending until the owner's accepted rerun recorded in 7.2.

- Phase 7 follow-up: removing submission entries from the model input made all four language probe tests and the eval test fail; omitting only the correct submission also made all five fail. Both mutations were reverted. The owner subsequently accepted the model runs as recorded in 7.2.

- Phase 8 release checks: migration tests 25 passed, including fresh and 0014 upgrades and downgrade to 0014; full backend 6335 passed, 15 skipped; frontend typecheck, lint (30 existing warnings), and 1874 tests passed; Playwright 6/6; Docker image build and `docker/smoke.sh` passed. No unintended render pins changed. The owner's subsequent image walkthrough is recorded in the phase 8 verification above.
- Phase 8 paid probes: the owner reported passing gpt-6.1-sol checker runs in fr/en/nl/de and `evals/check_exercise.py` on 27.11.2026; no further real-model probes (including `scripts/smoke.py` and drawing probes) or other provider/model runs were executed as part of phase 8.
- The earlier phase 6b note that unbound legacy choice cards show an unavailable notice was superseded by follow-up 27367be: unbound selections remain neutral and show no checker notice.

- Owner observation during pack repair: the four keys temporarily disappeared (4 → 0 → 4); this pattern has been observed twice. Recorded as an observation; no change to the repair behavior is implied.
