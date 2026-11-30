"""Stored entries as the browser reads them back (007 design 4.3, spec 018).

The one place that asks each tool what a stored call of it shows (`registry.shown`)
and hands the answer to the `StoredEntry` DTO, so the wire schemas never import the
services (`backend/CLAUDE.md`, layering). Both modes read their transcripts through it.
"""

from __future__ import annotations

from typing import Mapping

from app.api.schemas.chat import Entry, ToolEntry
from app.api.schemas.discussion import StoredEntry
from app.domain.board import clean_card
from app.domain.locale import DEFAULT_LOCALE, Locale
from app.domain.mode import Mode
from app.services.tools import registry
from app.services.tools.context import StoredView


def stored_entry(
    entry: Entry, locale: Locale = DEFAULT_LOCALE, mode: Mode = "discussion", view: StoredView = StoredView(),
    eligibility: Mapping[str, tuple[bool, str | None]] | None = None,
) -> StoredEntry:
    """`view` is what a parcours entry is read against: the current curriculum (a
    section's label) and progress (where the page turns now, and whether a start
    recorded without its `review` was one); for a révision, its chapters' curricula."""
    if isinstance(entry, ToolEntry):
        if entry.name == "display_board" and isinstance(entry.arguments.get("card"), dict):
            raw = entry.arguments["card"]
            card = clean_card(raw)
            ident = raw.get("exercise_id")
            if isinstance(ident, str) and eligibility is not None and ident in eligibility:
                eligible, reason = eligibility[ident]
                card.update(exercise_id=ident, status=raw.get("status"), eligible=eligible, reason=reason)
                if isinstance(raw.get("exercise_ref"), str):
                    card["exercise_ref"] = raw["exercise_ref"]
            elif raw.get("status") == "needs_review" and eligibility is not None:
                card["status"] = "needs_review"
            entry = entry.model_copy(update={"arguments": {**entry.arguments, "card": card}})
        shown = registry.shown(entry, mode, view)
        return StoredEntry.of(entry, locale, shown.marker, shown.fields)
    return StoredEntry.of(entry, locale)
