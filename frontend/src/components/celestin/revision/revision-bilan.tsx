/**
 * The « Bilan » of a révision (spec 020): per chapter of the révision, each section with the
 * student's latest self-assessment and its date (« pas encore testée » otherwise), where its
 * path stands when that helps, and the ways to work on it: the chapter's parcours, and the
 * cahier once the section is done. These are her own judgements, and the sheet says so.
 */

import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { ChapterHeading } from "@/components/celestin/chapter-row";
import { SectionLabel } from "@/components/celestin/section-label";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { useIsDesktop } from "@/hooks/use-is-desktop";
import { useCourseLanguage } from "@/lib/course-language";
import { formatDate } from "@/lib/i18n-format";
import { resultKey, setReviewLabel, type Assessment } from "@/lib/tutor/revision";
import type { CheckedExercise, RevisionChapter, RevisionSection } from "@/lib/tutor/types";
import { cn } from "@/lib/utils";
import { m } from "@/paraglide/messages";
import { OutcomeChip } from "./outcome";

const LINK = "text-xs font-semibold text-primary hover:underline";

export function RevisionBilan({
  open,
  onOpenChange,
  courseId,
  chapters,
  results,
  checked,
  onLabelsChanged,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  courseId: string;
  /** The révision's chapters, in course order. */
  chapters: RevisionChapter[];
  /** The latest self-assessment per section (`resultKey`). */
  results: ReadonlyMap<string, Assessment>;
  checked: CheckedExercise[];
  onLabelsChanged: () => Promise<void>;
}) {
  const isDesktop = useIsDesktop();
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        side={isDesktop ? "right" : "bottom"}
        className={cn(
          "flex flex-col gap-0 p-0",
          isDesktop ? "w-full sm:max-w-md" : "h-[85dvh] rounded-t-xl",
        )}
      >
        <SheetHeader className="border-b border-border px-4 py-3 text-left">
          <SheetTitle className="text-base">{m.revision_bilan_title()}</SheetTitle>
          <SheetDescription>{m.revision_bilan_lead()}</SheetDescription>
        </SheetHeader>
        <div className="min-h-0 flex-1 space-y-6 overflow-y-auto px-4 py-4">
          {chapters.map((chapter) => (
            <ChapterResults
              key={chapter.id}
              courseId={courseId}
              chapter={chapter}
              results={results}
              checked={checked.filter((item) => item.chapter_id === chapter.id)}
              onLabelsChanged={onLabelsChanged}
            />
          ))}
        </div>
      </SheetContent>
    </Sheet>
  );
}

function ChapterResults({
  courseId,
  chapter,
  results,
  checked,
  onLabelsChanged,
}: {
  courseId: string;
  chapter: RevisionChapter;
  results: ReadonlyMap<string, Assessment>;
  checked: CheckedExercise[];
  onLabelsChanged: () => Promise<void>;
}) {
  return (
    <section aria-labelledby={`bilan-${chapter.id}`}>
      <h3 id={`bilan-${chapter.id}`} className="text-sm font-bold">
        <ChapterHeading chapter={chapter} />
      </h3>
      <ul className="mt-2 divide-y divide-border rounded-lg border border-border bg-background">
        {chapter.sections.map((section) => (
          <SectionResult
            key={section.id}
            courseId={courseId}
            chapterId={chapter.id}
            section={section}
            result={results.get(resultKey(chapter.id, section.id)) ?? null}
            checked={checked.filter((item) => item.section_id === section.id)}
            onLabelsChanged={onLabelsChanged}
          />
        ))}
      </ul>
    </section>
  );
}

function SectionResult({
  courseId,
  chapterId,
  section,
  result,
  checked,
  onLabelsChanged,
}: {
  courseId: string;
  chapterId: string;
  section: RevisionSection;
  result: Assessment | null;
  checked: CheckedExercise[];
  onLabelsChanged: () => Promise<void>;
}) {
  const language = useCourseLanguage();
  return (
    <li className="px-3 py-2.5" data-section={section.id}>
      <SectionLabel section={section} className="text-xs" />
      <p lang={language} className="mt-0.5 text-sm font-medium">
        {section.title}
      </p>
      <p className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        {result ? (
          <>
            <OutcomeChip outcome={result.outcome} />
            <span>{m.revision_noted_on({ date: formatDate(result.at) })}</span>
          </>
        ) : (
          <span>{m.revision_not_tested()}</span>
        )}
        {section.state === "skipped" && (
          <span className="rounded border border-dashed border-muted-foreground/60 px-1">
            {m.lesson_state_skipped()}
          </span>
        )}
        {section.state === "todo" && (
          <span className="rounded border border-border px-1">{m.revision_section_todo()}</span>
        )}
      </p>
      {[false, true].map((review) => {
        const group = checked.filter((item) => item.review === review);
        return group.length ? (
          <div key={String(review)} className="mt-2 space-y-1">
            <p className="text-xs font-semibold">
              {review ? m.revision_review_exercises() : m.revision_checked()}
            </p>
            <ul>
              {group.map((item) => (
                <CheckedRow
                  key={`${item.exercise_ref ?? item.task_text}`}
                  item={item}
                  showControls={
                    Boolean(item.exercise_ref) &&
                    checked.findIndex(
                      (entry) =>
                        entry.exercise_ref?.split(/\s+/)[0] === item.exercise_ref?.split(/\s+/)[0],
                    ) === checked.indexOf(item)
                  }
                  courseId={courseId}
                  onLabelsChanged={onLabelsChanged}
                />
              ))}
            </ul>
          </div>
        ) : null;
      })}
      <p className="mt-1.5 flex gap-3">
        <Link
          to="/courses/$courseId/chapters/$chapterId"
          params={{ courseId, chapterId }}
          className={LINK}
        >
          {m.lesson_mode_path()}
        </Link>
        {section.state === "done" && (
          <Link
            to="/courses/$courseId/chapters/$chapterId/notebook"
            params={{ courseId, chapterId }}
            hash={section.id}
            className={LINK}
          >
            {m.chapter_notebook()}
          </Link>
        )}
      </p>
    </li>
  );
}

const VERDICTS = {
  correct: m.answer_correct,
  incorrect: m.answer_incorrect,
  precision: m.answer_precision,
  unit_differs: m.answer_unit_differs,
  form_differs: m.answer_form_differs,
};
const BASES = {
  material: m.answer_basis_material,
  computed: m.answer_basis_computed,
  both: m.answer_basis_both,
};

function CheckedRow({
  item,
  showControls,
  courseId,
  onLabelsChanged,
}: {
  item: CheckedExercise;
  showControls: boolean;
  courseId: string;
  onLabelsChanged: () => Promise<void>;
}) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState(false);
  const exercise = item.exercise_ref?.split(/\s+/)[0];
  const exerciseLabel = exercise ? m.revision_exercise_ref({ ref: exercise }) : "";
  const change = async (review: boolean | null) => {
    if (!exercise) return;
    setPending(true);
    setError(false);
    try {
      await setReviewLabel(courseId, item.chapter_id, exercise, review);
      await onLabelsChanged();
    } catch {
      setError(true);
    } finally {
      setPending(false);
    }
  };
  return (
    <li className="py-1 text-xs">
      <span lang={useCourseLanguage()}>
        {item.exercise_ref ?? m.revision_variant_quoted({ text: item.task_text ?? "" })}
      </span>{" "}
      <span
        className={cn(
          item.verdict === "correct" &&
            "text-[color:color-mix(in_oklab,var(--success)_60%,var(--board-foreground))]",
          item.verdict === "incorrect" &&
            "text-[color:color-mix(in_oklab,var(--destructive)_60%,var(--board-foreground))]",
        )}
      >
        {item.verdict === "correct" && <span aria-hidden="true">✓ </span>}
        {item.verdict === "incorrect" && <span aria-hidden="true">✗ </span>}
        {VERDICTS[item.verdict]()}
      </span>{" "}
      <span className="text-muted-foreground">
        {BASES[item.basis]()} · {formatDate(item.at)}
      </span>
      {showControls && exercise && (
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            disabled={pending}
            className={LINK}
            aria-label={`${item.review ? m.revision_unmark_review() : m.revision_mark_review()}: ${exerciseLabel}`}
            onClick={() => void change(!item.review)}
          >
            {item.review ? m.revision_unmark_review() : m.revision_mark_review()}: {exerciseLabel}
          </button>
          {item.review_source === "student" && (
            <button
              type="button"
              disabled={pending}
              className={LINK}
              aria-label={`${m.revision_reset_review()}: ${exerciseLabel}`}
              onClick={() => void change(null)}
            >
              {m.revision_reset_review()}: {exerciseLabel}
            </button>
          )}
        </div>
      )}
      {error && <p role="alert">{m.revision_label_failed()}</p>}
    </li>
  );
}
