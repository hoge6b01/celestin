"""Read material-provided keys and cut exercise statements without exposing solutions."""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import re
import unicodedata
from time import monotonic
from typing import Literal

from app.domain.answers.algebra import NotAlgebraic, parse_rational
from app.domain.answers.budget import BudgetExceeded, check_budget, deadline
from app.domain.answers.check import _collections, _equal, _normal_intervals
from app.domain.answers.kinds import ChoiceKey, ExpressionKey, IntervalKey, MappingKey, NumberKey, PointKey, Rule, SetKey, WordKey
from app.domain.answers.readers import read_choice, read_intervals, read_mapping, read_number, read_point, read_set, read_word
from app.domain.answers.variants import Evaluate, NotCheckable, Solve, task_key
from app.domain.language import CourseLanguage, by_language

LABEL_WORD = by_language(fr="Rappel", en="Review", nl="Herhaling", de="Wiederholung")
KEY_LABEL = by_language(fr="Clé", en="Key", nl="Sleutel", de="Schlüssel")
ANSWER_LABEL = by_language(fr=("Réponse", "Solution", "Corrigé", "Résultat"),
                           en=("Answer", "Solution", "Result", "Working"),
                           nl=("Antwoord", "Oplossing", "Resultaat", "Uitkomst"),
                           de=("Antwort", "Lösung", "Ergebnis", "Lösungsweg", "Rechnung"))
MEASURE_WORDS = by_language(fr=r"\b(?:mesure[rz]?|mesurer)\b", en=r"\b(?:measure|measuring)\b",
                            nl=r"\b(?:meet|meten)\b", de=r"\b(?:miss|messe|messen|misst)\b")
_PROCEDURE = by_language(fr=("Méthode", "Procédure"), en=("Method", "Procedure"),
                         nl=("Methode", "Werkwijze"), de=("Verfahren", "Methode"))
_DECIMAL_SEPARATOR = by_language(fr=",", en=".", nl=",", de=",")
_PLURAL_ENDINGS = by_language(fr=("s", "x"), en=("s", "es"), nl=("s", "en", "'s"), de=("e", "n", "en", "s"))
_SINGLE_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*", re.UNICODE)
_BOLD_HEADING = re.compile(r"^\s*\*\*\s*([^*:\n]+?)\s*(?::\s*\*\*|\*\*\s*:)")
_HEADING = re.compile(r"^####\s+(\d+\.\d+\.\d+)\b")
_H2 = re.compile(r"^##\s+(\d+)\.\s")
_FENCE = re.compile(r"^\s*(```|~~~)")
_FIGURE = re.compile(r"(?:\[\[?(?:figure|figuur|abbildung|diagram|afbeelding|image|illustration)(?:[:\s\]])|!\[|\b(?:figure required|abbildung erforderlich)\b)", re.I)
_SUB = re.compile(r"^\s*(?:[-*]\s*)?(?:\*\*)?([a-z])\)(?:\*\*)?\s*(.*)$", re.I)
_TABLE_SUB = re.compile(r"\|\s*(?:\*\*)?[a-z]\)(?:\*\*)?", re.I)
_TABLE_CELL_SUB = re.compile(r"^\s*(?:\*\*)?([a-z])\)(?:\*\*)?\s*(.*)$", re.I)
_ISSUE_FR = {
    "pack.label_outside": "la marque doit se trouver sous un exercice de la section des exercices",
    "pack.label_position": "la marque doit précéder les lignes de clés",
    "pack.label_length": "la marque doit contenir entre 1 et 60 caractères",
    "pack.label_duplicate": "marque de révision en double pour cet exercice",
    "pack.key_outside": "la clé doit se trouver sous un exercice de la section des exercices",
    "pack.key_duplicate": "clé en double pour cette partie de l'exercice",
    "pack.key_kind": "le type de réponse de la clé est inconnu",
    "pack.key_unreadable": "la clé n'est pas lisible dans la notation du cours",
    "pack.key_in_statement": "la réponse de la clé apparaît dans l'énoncé",
    "pack.key_choice_options": "les options de la clé ne sont pas correctement indiquées dans l'énoncé",
    "pack.key_statement": "l'énoncé de cette clé ne peut pas être extrait sans ambiguïté",
    "pack.key_task": "la tâche de vérification est mal formée",
    "pack.key_class": "l'expression de la clé n'appartient pas à la classe vérifiable",
    "pack.key_figure": "la clé ne peut pas vérifier une tâche qui dépend d'une figure ou d'une mesure",
}
DROPPED_KEY = by_language(fr="Clés non valides retirées ({ref}) ; vérification nécessaire.",
                          en="Invalid keys removed ({ref}); review is needed.",
                          nl="Ongeldige sleutels verwijderd ({ref}); controle is nodig.",
                          de="Ungültige Schlüssel entfernt ({ref}); Prüfung erforderlich.")
_EMPTY_VERIFY = by_language(fr=("Aucun.", "Aucune."), en=("None.",), nl=("Geen.",), de=("Keine.",))


def _stop_line(language: CourseLanguage) -> re.Pattern[str]:
    labels = (*ANSWER_LABEL[language], *_PROCEDURE[language], KEY_LABEL[language])
    words = "|".join(map(re.escape, labels))
    return re.compile(
        r"^\s*(?:(?:[-*>]|\d+[.)])\s*)*(?:\*\*\s*)?(?:" + words
        + r")(?:\s+[^:\n*]+)?\s*(?::\s*\*\*|\*\*\s*:|:)", re.I
    )


def _ambiguous_table_pipe(line: str) -> bool:
    in_math: str | None = None
    for index, char in enumerate(line):
        escaped = index > 0 and line[index - 1] == "\\"
        if char == "$" and not escaped:
            if in_math is None:
                in_math = "$"
            elif in_math == "$":
                in_math = None
        elif escaped and char in "([" and in_math is None:
            in_math = ")" if char == "(" else "]"
        elif escaped and char == in_math:
            in_math = None
        if char == "|" and (escaped or in_math):
            return True
    return in_math is not None


def _table_parts(markdown: str) -> dict[int, list[tuple[str, str]]]:
    """Index marked table rows and their headers; never mix sibling cell contents."""
    lines = markdown.splitlines()
    result: dict[int, list[tuple[str, str]]] = {}
    index = 0
    while index < len(lines):
        if not lines[index].lstrip().startswith("|"):
            index += 1
            continue
        end = index
        while end < len(lines) and lines[end].lstrip().startswith("|"):
            end += 1
        if any(_ambiguous_table_pipe(line) for line in lines[index:end]):
            index = end
            continue
        rows: dict[int, list[tuple[str, str]]] = {}
        for pos in range(index, end):
            cells = lines[pos].strip().strip("|").split("|")
            row: list[tuple[str, list[str]]] = []
            for cell in cells:
                marker = _TABLE_CELL_SUB.match(cell)
                if marker:
                    row.append((marker.group(1), [marker.group(2).strip()]))
                elif row:
                    row[-1][1].append(cell.strip())
            rows[pos] = [(letter, " ".join(value for value in values if value)) for letter, values in row]
        if any(rows.values()):
            result.update(rows)
        index = end
    return result


class _StatementLines:
    """Keep solutions out while allowing sequential, interleaved exercise parts."""

    def __init__(self, language: CourseLanguage, solution_headings: set[int], tables: dict[int, list[tuple[str, str]]]):
        self.stop = _stop_line(language)
        self.solution_headings = solution_headings
        self.tables = tables
        self.in_statement = True
        self.seen: set[str] = set()
        self.last: str | None = None

    def includes(self, line: str, index: int) -> bool:
        if self.is_stop(line, index):
            self.in_statement = False
            return False
        marker = _SUB.match(line)
        letters = [letter.casefold() for letter, _ in self.tables.get(index, [])]
        if marker:
            letters = [marker.group(1).casefold()]
        if letters:
            if not self.in_statement:
                if (self.last is None or any(letter in self.seen for letter in letters)
                        or ord(letters[0]) != ord(self.last) + 1
                        or any(ord(b) != ord(a) + 1 for a, b in zip(letters, letters[1:]))):
                    return False
                self.in_statement = True
            self.seen.update(letters)
            self.last = letters[-1]
        return self.in_statement

    def is_stop(self, line: str, index: int) -> bool:
        return bool(self.stop.match(line)) or index in self.solution_headings


def _key_line(language: CourseLanguage) -> re.Pattern[str]:
    return re.compile(rf"^\s*(?:[-*]\s+)?\*\*{re.escape(KEY_LABEL[language])}"
                      r"(?:\s+([^:]*?))?:\*\*\s*(.*)$", re.I)


def _review_line(language: CourseLanguage) -> re.Pattern[str]:
    return re.compile(rf"^\s*(?:[-*]\s+)?\*\*{re.escape(LABEL_WORD[language])}\s*:\*\*\s*(.*?)\s*$", re.I)


def _contains_label(text: str, language: CourseLanguage) -> bool:
    labels = (*ANSWER_LABEL[language], *_PROCEDURE[language], KEY_LABEL[language])
    words = "|".join(map(re.escape, labels))
    return bool(re.search(r"(?<!\w)(?:" + words + r")\s*(?:\*\*\s*)?:", text, re.I))


@dataclass(frozen=True)
class PackKey:
    key: object
    task: Evaluate | Solve | None = None
    status: Literal["material", "agrees", "needs_review"] = "material"


def _issue(ref: str, code: str):
    from app.domain.pack import ContentIssue
    return ContentIssue(f"exercice {ref}" if ref else "document", _ISSUE_FR[code], code)


def _task_split(text: str) -> tuple[str, str | None]:
    depth = 0
    for i, char in enumerate(text):
        if char in "({":
            depth += 1
        elif char in ")}":
            depth = max(0, depth - 1)
        elif char == "|" and depth == 0:
            return text[:i].strip(), text[i + 1:].strip()
    return text.strip(), None


def _read_key(text: str, language: CourseLanguage) -> tuple[object, str, Rule]:
    match = re.match(r"^(number|expression|interval|set|point|word|choice|mapping)(?:\s+(.+))?$", text, re.I)
    if not match:
        raise ValueError("pack.key_kind")
    if match.group(2) is None:
        raise ValueError("pack.key_unreadable")
    kind, value = match.group(1).lower(), match.group(2).strip()
    form = None
    form_match = re.search(r"\s+form\s+(unit|fraction|reduced|mixed|decimal|scientific|power|vertex|factored|expanded)\s*$", value)
    if form_match:
        form, value = form_match.group(1), value[:form_match.start()].strip()
    rule = Rule()
    round_match = re.search(r"\s+round\s+(-?\d+)\s*$", value)
    tolerance = re.search(r"\s+±\s*([^\s]+)\s*$", value)
    if round_match:
        rule, value = Rule("round", round=int(round_match.group(1))), value[:round_match.start()].strip()
    elif tolerance:
        parsed = read_number(tolerance.group(1), language)
        if parsed is None or not isinstance(parsed.quantity.value, Fraction) or parsed.quantity.value < 0:
            raise ValueError("pack.key_unreadable")
        rule, value = Rule("tolerance", tolerance=parsed.quantity.value), value[:tolerance.start()].strip()
    number_forms = {"unit", "fraction", "reduced", "mixed", "decimal", "scientific", "power"}
    expression_forms = {"vertex", "factored", "expanded"}
    if form is not None and not ((kind == "number" and form in number_forms) or
                                 (kind == "expression" and form in expression_forms)):
        raise ValueError("pack.key_unreadable")
    if kind in ("word", "choice", "mapping", "expression") and rule.mode != "exact":
        raise ValueError("pack.key_unreadable")
    if kind == "number":
        number = read_number(value, language)
        if number is None:
            raise ValueError("pack.key_unreadable")
        if number.approximate and rule.mode == "exact":
            rule = Rule("approx", round=number.quantity.decimals)
        return NumberKey(number.quantity, rule, form, number.remainder), kind, rule
    if kind == "expression":
        variables = set(re.findall(r"(?<![A-Za-z])([a-z])(?![A-Za-z])", value)) - {"e"}
        if len(variables) > 1:
            raise ValueError("pack.key_class")
        variable = next(iter(variables), "x")
        try:
            return ExpressionKey(parse_rational(value, language, variable), variable, form), kind, rule
        except (NotAlgebraic, BudgetExceeded):
            raise ValueError("pack.key_class") from None
    if kind == "set":
        result = read_set(value, language)
        if result is not None:
            return SetKey(result, rule), kind, rule
    if kind == "interval":
        result = read_intervals(value, language)
        if result is not None:
            return IntervalKey(result, rule), kind, rule
    if kind == "point":
        result = read_point(value, language)
        if result is not None:
            return PointKey(result, rule), kind, rule
    if kind == "word":
        accents = bool(re.search(r"\s+accents\s*$", value))
        value = re.sub(r"\s+accents\s*$", "", value)
        words = tuple(part.strip() for part in value.split(" / "))
        if all(words):
            return WordKey(words, accents), kind, rule
    if kind == "choice":
        choice = re.fullmatch(r"(\S+)\s+of\s+(.+)", value)
        if choice:
            options = tuple(choice.group(2).split())
            chosen = read_choice(choice.group(1), options, language)
            if chosen and len(options) == len(set(options)):
                return ChoiceKey(chosen, options), kind, rule
    if kind == "mapping":
        result = read_mapping(value)
        if result:
            return MappingKey(result), kind, rule
    raise ValueError("pack.key_unreadable")


def _read_task(text: str, language: CourseLanguage) -> Evaluate | Solve:
    from app.domain.expression import ExprError, parse

    solve = re.fullmatch(r"solve\s+(.+)", text, re.I)
    if solve:
        relation = solve.group(1)
        match = re.fullmatch(r"\s*(.+?)\s*(?:<=|>=|≤|≥|=|<|>)\s*(.+?)\s*", relation)
        if not match:
            raise ValueError("pack.key_task")
        variables = set(re.findall(r"(?<![A-Za-z])([a-z])(?![A-Za-z])", relation)) - {"e"}
        if len(variables) > 1:
            raise ValueError("pack.key_task")
        variable = next(iter(variables), "x")
        try:
            for side in match.groups():
                parse(side, frozenset({variable}), exact=True, language=language)
        except ExprError:
            raise ValueError("pack.key_task") from None
        return Solve(relation, variable)
    evaluate = re.fullmatch(r"eval\s+(.+?)\s+at\s+([a-z])\s*=\s*(.+)", text, re.I)
    if evaluate:
        try:
            parse(evaluate.group(1), frozenset({evaluate.group(2)}), exact=True, language=language)
            if read_number(evaluate.group(3), language) is None:
                raise ValueError("pack.key_task")
        except ExprError:
            raise ValueError("pack.key_task") from None
        return Evaluate(evaluate.group(1), evaluate.group(2), evaluate.group(3))
    raise ValueError("pack.key_task")


def _agreement_inner(key: object, task: Evaluate | Solve, kind: str, rule: Rule, language: CourseLanguage) -> str:
    computed = task_key(task, kind, rule, language)
    if isinstance(computed, NotCheckable):
        return "material"
    if isinstance(key, NumberKey) and isinstance(computed, NumberKey):
        if key.quantity.unit is not None or computed.quantity.unit is not None:
            verdict = _equal(computed.quantity.value, key.quantity.value, Rule(), 0)
            return "needs_review" if verdict == "incorrect" else "material"
        verdict = _equal(computed.quantity.value, key.quantity.value, rule, max(0, rule.round or 0))
    elif isinstance(key, SetKey) and isinstance(computed, SetKey):
        if isinstance(key.values, str) or isinstance(computed.values, str):
            verdict = "correct" if key.values == computed.values else "incorrect"
        else:
            verdict = _collections(tuple((v, max(0, rule.round or 0)) for v in computed.values), key.values, rule, ordered=False)
    elif isinstance(key, PointKey) and isinstance(computed, PointKey):
        verdict = _collections(tuple((v, max(0, rule.round or 0)) for v in computed.coords), key.coords, rule, ordered=True)
    elif isinstance(key, IntervalKey) and isinstance(computed, IntervalKey):
        actual, expected = _normal_intervals(computed.union), _normal_intervals(key.union)
        if actual is None or expected is None:
            return "material"
        if len(actual) != len(expected):
            return "needs_review"
        verdicts = []
        for a, b in zip(actual, expected):
            for left, right in ((a.low, b.low), (a.high, b.high)):
                if left.closed != right.closed:
                    verdicts.append("incorrect")
                elif left.value is None or right.value is None:
                    verdicts.append("correct" if left.value is right.value else "incorrect")
                else:
                    verdicts.append(_equal(left.value, right.value, rule, max(0, rule.round or 0)))
        verdict = "incorrect" if "incorrect" in verdicts else "undecided" if "undecided" in verdicts else "correct"
    else:
        return "material"
    return "agrees" if verdict == "correct" else "needs_review" if verdict == "incorrect" else "material"


def _agreement(key: object, task: Evaluate | Solve, kind: str, rule: Rule, language: CourseLanguage) -> str:
    token = deadline.set(monotonic() + 0.05)
    try:
        result = _agreement_inner(key, task, kind, rule, language)
        check_budget()
        return result
    except BudgetExceeded:
        return "material"
    finally:
        deadline.reset(token)


def _leak_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("−", "-")
    text = re.sub(r"\\(?:mathrm|text)\s*\{([^{}]*)\}", r"\1", text)
    return (text.replace(r"\,", " ").replace(r"\{", "{").replace(r"\}", "}")
            .replace("$", "").replace("**", "").replace("__", ""))


_NUMBER_IN_TEXT = re.compile(r"(?<![\w\d])[+\-]?(?:\d+[ \t]+\d+[ \t]*/[ \t]*\d+|(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[.,]\d+)*(?:[ \t]*/[ \t]*\d+)?)(?!\d)")
_UNIT_AFTER_NUMBER = re.compile(r"[ \t]*(km/h|m/s|°C|€|%|[A-Za-z]+(?:[²³23])?)(?!\w)")


def _number_form(text: str, language: CourseLanguage) -> str:
    text = _leak_text(text)
    if re.search(r"\d\s+\d+\s*/\s*\d", text):
        return "mixed"
    if re.search(r"\d\s*/\s*\d", text):
        return "fraction"
    return "decimal" if _DECIMAL_SEPARATOR[language] in text else "integer"


def _key_in_statement(statement: str, key: object, source: str, language: CourseLanguage) -> bool:
    text = _leak_text(statement)
    if isinstance(key, NumberKey):
        for match in _NUMBER_IN_TEXT.finditer(text):
            candidate = match.group()
            if _number_form(candidate, language) != _number_form(key.quantity.written, language):
                continue
            if key.quantity.unit is not None:
                unit = _UNIT_AFTER_NUMBER.match(text, match.end())
                if not unit:
                    continue
                candidate += " " + unit.group(1)
            number = read_number(candidate, language)
            if (number is not None and number.quantity.value == key.quantity.value
                    and (key.quantity.unit is None or number.quantity.unit == key.quantity.unit)):
                return True
        return False
    if isinstance(key, (SetKey, IntervalKey, PointKey, ExpressionKey)):
        value = re.sub(r"^(?:set|interval|point|expression)\s+", "", source, flags=re.I)
        value = re.sub(r"\s+(?:form\s+\w+|round\s+-?\d+|±\s*\S+)\s*$", "", value)
        normal = lambda s: re.sub(r"\s+", "", _leak_text(s)).casefold()
        needle = normal(value)
        return bool(needle and needle in normal(text))
    return False


def _word_forms_from_statement(key: WordKey, statement: str, language: CourseLanguage) -> WordKey:
    originals = [read_word(word, key.accents, language) for word in key.words
                 if _SINGLE_WORD.fullmatch(unicodedata.normalize("NFKC", word))]
    known = {read_word(word, key.accents, language) for word in key.words}
    additions: list[str] = []
    for match in _SINGLE_WORD.finditer(unicodedata.normalize("NFKC", statement)):
        candidate = match.group()
        normalized = read_word(candidate, key.accents, language)
        if normalized in known:
            continue
        if any(normalized == original + ending or original == normalized + ending
               for original in originals for ending in _PLURAL_ENDINGS[language]):
            additions.append(candidate)
            known.add(normalized)
    return WordKey(key.words + tuple(additions), key.accents)


def _solution_heading_indexes(markdown: str, language: CourseLanguage) -> set[int]:
    """Find bold blocks containing a key answer without interpreting their headings."""
    lines = markdown.splitlines()
    result: set[int] = set()
    start = 0
    outside_fence = False
    while start < len(lines):
        if _FENCE.match(lines[start]):
            outside_fence = not outside_fence
            start += 1
            continue
        if outside_fence or not _HEADING.match(lines[start]):
            start += 1
            continue
        end = start + 1
        fenced = False
        while end < len(lines):
            if _FENCE.match(lines[end]):
                fenced = not fenced
            elif not fenced and re.match(r"^#{1,4}\s", lines[end]):
                break
            end += 1
        candidates: list[tuple[object, str]] = []
        fenced = False
        for line in lines[start + 1:end]:
            if _FENCE.match(line):
                fenced = not fenced
                continue
            match = _key_line(language).match(line) if not fenced else None
            if match:
                source, _ = _task_split(match.group(2))
                try:
                    key, _, _ = _read_key(source, language)
                except (ValueError, BudgetExceeded, NotAlgebraic):
                    continue
                candidates.append((key, source))
        fenced = False
        for i in range(start + 1, end):
            line = lines[i]
            if _FENCE.match(line):
                fenced = not fenced
                continue
            if fenced or not _BOLD_HEADING.match(line) or _review_line(language).match(line):
                continue
            block = [line]
            for following in lines[i + 1:end]:
                if (not following.strip() or _BOLD_HEADING.match(following) or _SUB.match(following)
                        or _FENCE.match(following) or _stop_line(language).match(following)):
                    break
                block.append(following)
            if any(_key_in_statement("\n".join(block), key, source, language) for key, source in candidates):
                result.add(i)
        start = end
    return result


def _subref_exists(markdown: str, heading: str, suffix: str, language: CourseLanguage,
                   solution_headings: set[int], tables: dict[int, list[tuple[str, str]]]) -> bool:
    target = suffix.split()
    active, fenced, selected = False, False, False
    found = False
    named = len(target) == 1
    statement = _StatementLines(language, solution_headings, tables)
    for index, line in enumerate(markdown.splitlines()):
        if _FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        if active and re.match(r"^#{1,4}\s", line):
            break
        match = _HEADING.match(line)
        if match and match.group(1) == heading:
            active = True
            continue
        if not active:
            continue
        if _review_line(language).match(line):
            continue
        if not statement.includes(line, index):
            selected = False
            continue
        if index in tables:
            selected = False
            for letter, contents in tables[index]:
                if letter.casefold() + ")" == target[0].casefold():
                    if found:
                        return False
                    found = True
                    if len(target) == 2 and re.search(rf"(?<!\w){re.escape(target[1])}(?!\w)", contents, re.I):
                        named = True
            continue
        marker = _SUB.match(line)
        if marker:
            selected = marker.group(1).casefold() + ")" == target[0].casefold()
            if selected and found:
                return False
            found = found or selected
        if selected and len(target) == 2 and re.search(rf"(?<!\w){re.escape(target[1])}(?!\w)", line, re.I):
            named = True
    return found and named


def _figure_refs(markdown: str, language: CourseLanguage, solution_headings: set[int],
                 tables: dict[int, list[tuple[str, str]]]) -> set[str]:
    refs: set[str] = set()
    current, fenced = None, False
    statement = _StatementLines(language, solution_headings, tables)
    for index, line in enumerate(markdown.splitlines()):
        if _FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        if match := _HEADING.match(line):
            current, statement = match.group(1), _StatementLines(language, solution_headings, tables)
            continue
        if re.match(r"^#{1,4}\s", line):
            current = None
        if _review_line(language).match(line):
            continue
        if current and statement.includes(line, index) and (
            _FIGURE.search(line) or re.search(MEASURE_WORDS[language], line, re.I)
        ):
            refs.add(current)
    return refs


def parse_pack(markdown: str, language: CourseLanguage, exercises_section: int | None = None):
    keys: dict[str, PackKey] = {}
    labels: dict[str, str] = {}
    seen_labels: set[str] = set()
    issues = []
    heading, section, fenced = None, None, False
    key_seen = False
    seen: set[str] = set()
    solution_headings = _solution_heading_indexes(markdown, language)
    tables = _table_parts(markdown)
    figure_refs = _figure_refs(markdown, language, solution_headings, tables)
    label = _key_line(language)
    review = _review_line(language)
    for line in markdown.splitlines():
        if _FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        if match := _H2.match(line):
            section, heading = int(match.group(1)), None
        elif line.startswith("## "):
            section, heading = None, None
        elif line.startswith("### "):
            heading = None
        elif match := _HEADING.match(line):
            heading = match.group(1)
            key_seen = False
        elif line.startswith("#### "):
            heading = None
        if mark := review.match(line):
            if not heading or section is None or section != (exercises_section if exercises_section is not None else int(heading.split(".")[0])):
                issues.append(_issue(heading or "", "pack.label_outside"))
            elif key_seen:
                issues.append(_issue(heading, "pack.label_position"))
            elif heading in seen_labels:
                labels.pop(heading, None)
                issues.append(_issue(heading, "pack.label_duplicate"))
            else:
                seen_labels.add(heading)
                text = mark.group(1).strip()
                if not 1 <= len(text) <= 60:
                    issues.append(_issue(heading, "pack.label_length"))
                else:
                    labels[heading] = text
            continue
        match = label.match(line)
        if not match:
            continue
        if section is None or (exercises_section is not None and section != exercises_section):
            continue
        key_seen = True
        suffix = (match.group(1) or "").strip()
        ref = f"{heading} {suffix}".strip() if heading else ""
        valid_suffix = not suffix or bool(re.fullmatch(r"[a-z]\)(?:\s+[a-z])?", suffix, re.I))
        safe_ref = ref if valid_suffix else heading or ""
        if not heading or section != (exercises_section if exercises_section is not None else int(heading.split(".")[0])):
            issues.append(_issue(safe_ref, "pack.key_outside"))
            continue
        if not valid_suffix:
            issues.append(_issue(heading, "pack.key_unreadable"))
            continue
        if suffix and not _subref_exists(markdown, heading, suffix, language, solution_headings, tables):
            issues.append(_issue(ref, "pack.key_unreadable"))
            continue
        if heading in figure_refs:
            issues.append(_issue(ref, "pack.key_figure"))
            continue
        if ref in seen:
            issues.append(_issue(ref, "pack.key_duplicate"))
            continue
        seen.add(ref)
        try:
            source, task_text = _task_split(match.group(2))
            key, kind, rule = _read_key(source, language)
            task = _read_task(task_text, language) if task_text is not None else None
            statement = exercise_statement(markdown, ref, language, pack_key=PackKey(key),
                                           _solution_headings=solution_headings, _validate_choice=False, _tables=tables)
            if isinstance(key, ChoiceKey):
                sub = suffix.split()[0] if suffix else None
                if statement is not None and not choice_options_present(statement, key, sub=sub):
                    raise ValueError("pack.key_choice_options")
            if statement is None:
                raise ValueError("pack.key_statement")
            if _key_in_statement(statement, key, source, language):
                raise ValueError("pack.key_in_statement")
            if isinstance(key, WordKey):
                key = _word_forms_from_statement(key, statement, language)
            status = _agreement(key, task, kind, rule, language) if task else "material"
            keys[ref] = PackKey(key, task, status)
        except (ValueError, BudgetExceeded, NotAlgebraic) as error:
            code = str(error) if str(error).startswith("pack.key_") else "pack.key_unreadable"
            issues.append(_issue(ref, code))
    return keys, labels, issues


def pack_keys(markdown: str, language: CourseLanguage, exercises_section: int | None = None):
    keys, _, issues = parse_pack(markdown, language, exercises_section)
    return keys, issues


def choice_options_present(statement: str, key: ChoiceKey, *, sub: str | None = None) -> bool:
    """Every option must be explicitly labelled with a nonempty value in the cut text."""
    if sub:
        statement = re.sub(r"(?im)^\s*(?:[-*]\s*)?" + re.escape(sub) + r"\s*", "", statement, count=1)
    options = key.options
    folded = [option.casefold() for option in options]
    if (not 2 <= len(options) <= 4 or len(set(folded)) != len(options)
            or not all(re.fullmatch(r"[A-Za-z0-9_-]{1,8}", option) for option in options)):
        return False
    alternatives = "|".join([*(re.escape(option) for option in sorted(options, key=len, reverse=True)),
                            r"[A-Za-z0-9]"])
    pattern = re.compile(r"(?<!\w)(?:\((" + alternatives + r")\)|(" + alternatives + r")[.)])(?=\s)", re.I)
    matches = list(pattern.finditer(statement))
    ids = [(match.group(1) or match.group(2)).casefold() for match in matches]
    if len(ids) != len(options) or set(ids) != set(folded):
        return False
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(statement)
        if not statement[match.end():end].strip(" \t\r\n,;:-–—*_"):
            return False
    return True


def _plain_emphasis(text: str) -> str:
    """Remove paired Markdown strong emphasis, preserving its contents as plain text."""
    return re.sub(r"(?<![\\\w])(\*\*|__)(?=\S)(.+?)(?<=\S)(?<!\\)\1(?!\w)", r"\2", text,
                  flags=re.DOTALL)


def exercise_statement(markdown: str, ref: str, language: CourseLanguage,
                       *, pack_key: PackKey | None = None,
                       _solution_headings: set[int] | None = None,
                       _validate_choice: bool = True,
                       _tables: dict[int, list[tuple[str, str]]] | None = None) -> str | None:
    parts = ref.split(maxsplit=1)
    ident = parts[0]
    sub = parts[1].split()[0] if len(parts) > 1 else None
    active, fenced, cut_found = False, False, False
    seen_sub, selected, found, whole_open = False, False, False, True
    table_parts, line_parts = False, []
    stem: list[str] = []
    chosen: list[str] = []
    whole: list[str] = []
    if _solution_headings is None:
        _solution_headings = _solution_heading_indexes(markdown, language)
    if _tables is None:
        _tables = _table_parts(markdown)
    statement_lines = _StatementLines(language, _solution_headings, _tables)
    for index, line in enumerate(markdown.splitlines()):
        if _FENCE.match(line):
            fenced = not fenced
            if active:
                return None
            continue
        if fenced:
            continue
        if active and re.match(r"^#{1,4}\s", line):
            break
        heading = _HEADING.match(line)
        if heading and heading.group(1) == ident:
            active = True
            continue
        if not active:
            continue
        if _review_line(language).match(line):
            continue
        if statement_lines.is_stop(line, index):
            cut_found, whole_open = True, False
        if not statement_lines.includes(line, index):
            selected = False
            continue
        if index in _tables:
            selected = False
            if _tables[index]:
                seen_sub, table_parts = True, True
            for letter, contents in _tables[index]:
                if sub is not None and letter.casefold() + ")" == sub.casefold():
                    if found or not contents:
                        return None
                    found = True
                    chosen.append(f"{letter}) {contents}")
            continue
        marker = _SUB.match(line)
        if _TABLE_SUB.search(line):
            seen_sub, table_parts = True, True
        if marker:
            seen_sub = True
            line_parts.append(marker.group(1))
            selected = sub is not None and marker.group(1).casefold() + ")" == sub.casefold()
            if selected and found:
                return None
            found = found or selected
        if whole_open:
            whole.append(line)
        if selected:
            chosen.append(line)
        elif not seen_sub:
            stem.append(line)
    if not active or not cut_found:
        return None
    if pack_key is None:
        parsed, issues = pack_keys(markdown, language)
        found_key = parsed.get(ref)
        if found_key and not any(issue.where == f"exercice {ref}" for issue in issues):
            pack_key = found_key
    choice_key = pack_key.key if pack_key and isinstance(pack_key.key, ChoiceKey) else None
    if sub:
        if not found:
            return None
        statement = _plain_emphasis("\n".join(stem + chosen).strip())
    else:
        if seen_sub and (choice_key is None or table_parts
                         or any(not part.isupper() for part in line_parts)):
            return None
        statement = _plain_emphasis("\n".join(whole).strip())
    if (not statement or _contains_label(statement, language) or _FIGURE.search(statement)
            or re.search(MEASURE_WORDS[language], statement, re.I)):
        return None
    if _validate_choice and choice_key is not None and not choice_options_present(statement, choice_key, sub=sub):
        return None
    return statement


def drop_invalid_keys(markdown: str, language: CourseLanguage, issues: list, last_section: int,
                      exercises_section: int | None = None) -> tuple[str, int]:
    """Remove only key lines identified by validation and add content-free review notes."""
    refs = {issue.where.removeprefix("exercice ") for issue in issues if issue.where.startswith("exercice ")}
    outside = any(issue.code == "pack.key_outside" and issue.where == "document" for issue in issues)
    label = _key_line(language)
    lines, heading, section_number, fenced, removed = [], None, None, False, 0
    for line in markdown.splitlines():
        if _FENCE.match(line):
            fenced = not fenced
        if not fenced and (match := _H2.match(line)):
            section_number = int(match.group(1))
        elif not fenced and re.match(r"^##\s", line):
            section_number = None
        if not fenced and (match := _HEADING.match(line)):
            heading = match.group(1)
        elif not fenced and re.match(r"^#{1,3}\s", line):
            heading = None
        match = label.match(line) if not fenced else None
        suffix = (match.group(1) or "").strip() if match else ""
        ref = f"{heading} {suffix}".strip() if heading else ""
        invalid_suffix = bool(suffix and not re.fullmatch(r"[a-z]\)(?:\s+[a-z])?", suffix, re.I))
        in_exercises = exercises_section is None or section_number == exercises_section
        if in_exercises and match and (ref in refs or (invalid_suffix and heading in refs) or (not ref and outside)):
            removed += 1
            continue
        lines.append(line)
    if not removed:
        return markdown, 0
    section = next((i for i, line in enumerate(lines) if re.match(rf"^##\s+{last_section}\.\s", line)), None)
    if section is None:
        return markdown, 0
    end = next((i for i in range(section + 1, len(lines)) if re.match(r"^##\s", lines[i])), len(lines))
    existing = lines[section + 1:end]
    existing = [line for line in existing if line.strip() not in _EMPTY_VERIFY[language]]
    numbers = [int(match.group(1)) for line in existing if (match := re.match(r"^(\d+)\.\s", line))]
    start = max(numbers, default=0) + 1
    groups = {ref.split()[0] for ref in refs}
    if outside:
        groups.add("document")
    messages = [DROPPED_KEY[language].format(ref=ref) for ref in sorted(groups)]
    messages = [message for message in messages if not any(message in line for line in existing)]
    notes = [f"{start + i}. {message}" for i, message in enumerate(messages)]
    lines[section + 1:end] = existing + ([""] if existing and existing[-1].strip() else []) + notes + [""]
    return "\n".join(lines).rstrip() + ("\n" if markdown.endswith("\n") else ""), removed


def drop_invalid_labels(markdown: str, language: CourseLanguage, issues: list,
                        exercises_section: int | None = None) -> tuple[str, int]:
    """Drop invalid label lines without creating a verification item or logging their text."""
    label_issues = [issue for issue in issues if issue.code.startswith("pack.label_")]
    refs = {issue.where.removeprefix("exercice ") for issue in label_issues if issue.where.startswith("exercice ")}
    outside = any(issue.code == "pack.label_outside" and issue.where == "document" for issue in label_issues)
    review = _review_line(language)
    lines, heading, section, fenced, removed = [], None, None, False, 0
    for line in markdown.splitlines():
        if _FENCE.match(line):
            fenced = not fenced
        if not fenced and (match := _H2.match(line)):
            section, heading = int(match.group(1)), None
        elif not fenced and re.match(r"^#{1,3}\s", line):
            heading = None
            if line.startswith("## "):
                section = None
        elif not fenced and (match := _HEADING.match(line)):
            heading = match.group(1)
        elif not fenced and line.startswith("#### "):
            heading = None
        if not fenced and review.match(line) and (heading in refs or (heading is None and outside)):
            removed += 1
            continue
        lines.append(line)
    if not removed:
        return markdown, 0
    return "\n".join(lines) + ("\n" if markdown.endswith("\n") else ""), removed
