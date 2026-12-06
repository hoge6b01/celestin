from fractions import Fraction as F

import pytest

from app.domain.answers.keys import drop_invalid_keys, exercise_statement, pack_keys
from app.domain.answers.kinds import NumberKey, SetKey


@pytest.mark.parametrize("language,label,answer", [
    ("fr", "Clé", "Réponse"), ("en", "Key", "Answer"),
    ("nl", "Sleutel", "Antwoord"), ("de", "Schlüssel", "Antwort"),
])
def test_keys_and_statement_in_every_language(language, label, answer):
    pack = f"""# T
## 6. Exercises
### 6.1 Topic
#### 6.1.1
Calculate 2+2.
**{answer}:** 4
**{label}:** number 4
"""
    keys, issues = pack_keys(pack, language, 6)
    assert not issues and isinstance(keys["6.1.1"].key, NumberKey)
    assert keys["6.1.1"].key.quantity.value == F(4)
    assert exercise_statement(pack, "6.1.1", language) == "Calculate 2+2."


def test_subitems_are_cut_without_siblings_or_solution():
    pack = """## 6. Aufgaben
### 6.1 Aufgaben
#### 6.1.2
Berechne:
a) 2+2
b) 3+3
**Antwort:** a) 4, b) 6
**Schlüssel a):** number 4
**Schlüssel b):** number 6
"""
    keys, issues = pack_keys(pack, "de", 6)
    assert not issues and set(keys) == {"6.1.2 a)", "6.1.2 b)"}
    assert exercise_statement(pack, "6.1.2 b)", "de") == "Berechne:\nb) 3+3"
    assert exercise_statement(pack, "6.1.2", "de") is None
    bad = pack.replace("Schlüssel b)", "Schlüssel z)")
    _, issues = pack_keys(bad, "de", 6)
    assert [issue.code for issue in issues] == ["pack.key_unreadable"]


def test_issues_fences_and_task_agreement():
    pack = """## 6. Aufgaben
### 6.1 Aufgaben
```
**Schlüssel:** number 999
```
#### 6.1.2
Löse x²-5x+6=0.
**Schlüssel:** set {2; 3} | solve x²-5x+6=0
#### 6.1.3
Löse x=2.
**Schlüssel:** number 3 | solve x=2
#### 6.1.4
**Schlüssel:** number drei
"""
    keys, issues = pack_keys(pack, "de", 6)
    assert isinstance(keys["6.1.2"].key, SetKey) and keys["6.1.2"].status == "agrees"
    assert keys["6.1.3"].status == "needs_review"
    assert [issue.code for issue in issues] == ["pack.key_unreadable"]


def test_measurements_figures_and_methods_are_never_bound():
    for statement in ("Miss die Strecke.", "[[Abbildung erforderlich]]", "[Abbildung: ein Dreieck]", "![diagram](image.png)"):
        pack = f"#### 6.1.1\n{statement}\n**Antwort:** 4\n"
        assert exercise_statement(pack, "6.1.1", "de") is None
    pack = "#### 6.1.1\nBerechne 2+2.\n**Verfahren:** 2+2=4\n**Antwort:** 4\n"
    assert exercise_statement(pack, "6.1.1", "de") == "Berechne 2+2."
    assert exercise_statement("#### 6.1.1\nBerechne 2+2.\n", "6.1.1", "de") is None
    pack = "## 6. Aufgaben\n### 6.1\n#### 6.1.1\nMiss die Strecke.\n**Schlüssel:** number 2\n"
    keys, issues = pack_keys(pack, "de", 6)
    assert not keys and [issue.code for issue in issues] == ["pack.key_figure"]


def test_malformed_tasks_and_non_x_variables():
    pack = """## 6. Aufgaben
### 6.1 Aufgaben
#### 6.1.1
Löse t+1=3.
**Schlüssel:** number 2 | solve t=2
#### 6.1.2
**Schlüssel:** number 3 | solve x+=2
"""
    keys, issues = pack_keys(pack, "de", 6)
    assert keys["6.1.1"].status == "agrees"
    assert [issue.code for issue in issues] == ["pack.key_task"]


def test_invalid_suffix_never_enters_issue_metadata():
    pack = "## 6. Aufgaben\n### 6.1\n#### 6.1.1\n**Schlüssel secretword:** number 2\n"
    _, issues = pack_keys(pack, "de", 6)
    assert issues[0].where == "exercice 6.1.1"
    assert "secretword" not in repr(issues)


@pytest.mark.parametrize("line", ["word hallo round 2", "number 2 form factored", "expression x form fraction", "number"])
def test_key_rejects_rules_and_forms_that_do_not_apply(line):
    pack = f"## 6. Aufgaben\n### 6.1\n#### 6.1.1\n**Schlüssel:** {line}\n"
    _, issues = pack_keys(pack, "de", 6)
    assert [issue.code for issue in issues] == ["pack.key_unreadable"]


@pytest.mark.parametrize("language,label", [("fr", "Clé"), ("en", "Key"),
                                             ("nl", "Sleutel"), ("de", "Schlüssel")])
def test_chained_fraction_is_unreadable_in_key_and_answer(language, label):
    from app.domain.answers.check import check

    pack = f"## 6. Exercises\n#### 6.1.1\nCalculate the fraction.\n**{label}:** number 2 / 3 / 6\n"
    keys, issues = pack_keys(pack, language, 6)
    assert not keys and [issue.code for issue in issues] == ["pack.key_unreadable"]
    valid = pack.replace("2 / 3 / 6", "3/4")
    keys, issues = pack_keys(valid, language, 6)
    assert not issues and check(keys["6.1.1"].key, "2 / 3 / 6", language).verdict == "unreadable"
    assert check(keys["6.1.1"].key, "3/4", language).verdict == "correct"
    mixed = valid.replace("3/4", "2 1/4")
    keys, issues = pack_keys(mixed, language, 6)
    assert not issues and check(keys["6.1.1"].key, "2 1/4", language).verdict == "correct"


def test_keyed_units_do_not_claim_unproven_task_agreement():
    pack = "## 6. Aufgaben\n### 6.1 Aufgaben\n#### 6.1.1\nBerechne die Länge.\n**Schlüssel:** number 2 m | solve x=2\n"
    keys, issues = pack_keys(pack, "de", 6)
    assert not issues and keys["6.1.1"].status == "material"
    mismatch = "## 6. Aufgaben\n### 6.1 Aufgaben\n#### 6.1.1\nBerechne die Masse.\n**Schlüssel:** number 3001 g | eval 3000 at x = 0\n"
    keys, issues = pack_keys(mismatch, "de", 6)
    assert not issues and keys["6.1.1"].status == "needs_review"
    keys, issues = pack_keys(mismatch.replace("3001 g |", "3001 g ±2 |"), "de", 6)
    assert not issues and keys["6.1.1"].status == "needs_review"
    keys, issues = pack_keys(mismatch.replace("3001 g", "3000 g"), "de", 6)
    assert not issues and keys["6.1.1"].status == "material"


def test_inequality_task_agreement_and_named_part_cut():
    pack = """## 6. Aufgaben
### 6.1 Aufgaben
#### 6.1.1
Berechne:
a) Bestimme u und A.
b) Berechne etwas anderes.
**Antwort:** Lösungen
**Schlüssel a) u:** number 2
#### 6.1.2
Löse x > 2.
**Schlüssel:** interval ]2; +∞[ | solve x>2
"""
    keys, issues = pack_keys(pack, "de", 6)
    assert not issues and keys["6.1.2"].status == "agrees"
    assert exercise_statement(pack, "6.1.1 a) u", "de") == "Berechne:\na) Bestimme u und A."


def test_recomputation_disagreement_and_bounded_inconclusive_task():
    pack = """## 6. Aufgaben
### 6.1 Aufgaben
#### 6.1.1
Löse die Gleichung.
**Schlüssel:** set {2; 4} | solve x²-5x+6=0
#### 6.1.2
Löse die Gleichung.
**Schlüssel:** number 4 | solve x^25=4
"""
    keys, issues = pack_keys(pack, "de", 6)
    assert not issues
    assert keys["6.1.1"].status == "needs_review"
    assert keys["6.1.2"].status == "material"


def test_recomputation_budget_exhaustion_cannot_claim_agreement(monkeypatch):
    import app.domain.answers.keys as module
    from app.domain.answers.budget import BudgetExceeded
    monkeypatch.setattr(module, "_agreement_inner", lambda *args: (_ for _ in ()).throw(BudgetExceeded()))
    pack = "## 6. Aufgaben\n### 6.1\n#### 6.1.1\nLöse die Gleichung.\n**Schlüssel:** number 2 | solve x=2\n"
    keys, issues = pack_keys(pack, "de", 6)
    assert not issues and keys["6.1.1"].status == "material"


@pytest.mark.parametrize("language,key,answer,extras", [
    ("de", "Schlüssel", "Antwort", ("Ergebnis", "Lösungsweg", "Rechnung")),
    ("fr", "Clé", "Réponse", ("Corrigé", "Résultat")),
    ("en", "Key", "Answer", ("Result", "Working")),
    ("nl", "Sleutel", "Antwoord", ("Resultaat", "Uitkomst")),
])
@pytest.mark.parametrize("format_line", ["- **{word}:** x = 4", "**{word}**: x = 4",
                                          "{word}: x = 4", "> **{word}:** x = 4",
                                          "* {word}: x = 4", "1. **{word}:** x = 4"])
def test_statement_never_exposes_answer_labels(language, key, answer, extras, format_line):
    for word in (answer, *extras):
        pack = f"## 6. Tasks\n### 6.1\n#### 6.1.1\nCalculate.\n{format_line.format(word=word)}\n**{key}:** number 4\n"
        result = exercise_statement(pack, "6.1.1", language)
        assert result is None or "x = 4" not in result


@pytest.mark.parametrize("language,key,answer", [
    ("de", "Schlüssel", "Ergebnis"), ("fr", "Clé", "Résultat"),
    ("en", "Key", "Result"), ("nl", "Sleutel", "Uitkomst"),
])
def test_embedded_answer_label_blocks_statement(language, key, answer):
    pack = f"## 6. Tasks\n### 6.1\n#### 6.1.1\nCalculate. Here {answer}: x = 4\n**{key}:** number 4\n"
    assert exercise_statement(pack, "6.1.1", language) is None


@pytest.mark.parametrize("bullet", ["-", "*"])
def test_bulleted_keys_are_read_and_invalid_ones_are_removed(bullet):
    pack = (f"## 6. Tasks\n### 6.1\n#### 6.1.1\nCalculate.\n{bullet} **Key:** number 4\n"
            f"#### 6.1.2\nCalculate.\n{bullet} **Key:** number invalid\n## 7. Review\nNone.\n")
    keys, issues = pack_keys(pack, "en", 6)
    assert set(keys) == {"6.1.1"} and [issue.code for issue in issues] == ["pack.key_unreadable"]
    cleaned, count = drop_invalid_keys(pack, "en", issues, 7)
    assert count == 1 and f"{bullet} **Key:** number 4" in cleaned and "number invalid" not in cleaned


def test_bulleted_key_does_not_imply_a_measurement():
    pack = "## 6. Tasks\n### 6.1\n#### 6.1.1\nCalculate.\n- **Key:** word measure\n"
    keys, issues = pack_keys(pack, "en", 6)
    assert set(keys) == {"6.1.1"} and not issues


def test_key_legend_outside_exercise_section_is_ignored():
    pack = ("## 1. Introduction\n**Key:** a legend\n#### 1.1.1\n**Key:** a legend\n"
            "## 6. Exercises\n### 6.1\n#### 6.1.1\nCalculate 2+2.\n**Key:** number 4\n"
            "## 7. Review\n- **Key:** a legend\n")
    keys, issues = pack_keys(pack, "en", 6)
    assert set(keys) == {"6.1.1"} and not issues


def test_key_removal_keeps_legend_outside_exercises():
    pack = ("## 1. Introduction\n#### 6.1.1\n**Key:** legend\n"
            "## 6. Exercises\n### 6.1\n#### 6.1.1\n- **Key:** number invalid\n"
            "## 7. Review\nNone.\n")
    _, issues = pack_keys(pack, "en", 6)
    cleaned, count = drop_invalid_keys(pack, "en", issues, 7, 6)
    assert count == 1 and "**Key:** legend" in cleaned and "number invalid" not in cleaned


def test_interleaved_subquestion_keys_do_not_hide_later_subquestions():
    pack = ("## 6. Exercises\n### 6.1\n#### 6.1.1\na) Calculate 2+2.\n"
            "- **Key a):** number 4\nb) Calculate 2+3.\n* **Key b):** number 5\n")
    keys, issues = pack_keys(pack, "en", 6)
    assert not issues and set(keys) == {"6.1.1 a)", "6.1.1 b)"}


@pytest.mark.parametrize("language,label", [("de", "Schlüssel"), ("fr", "Clé"),
                                             ("en", "Key"), ("nl", "Sleutel")])
@pytest.mark.parametrize("option_lines", ["A) 3\nB) 4\nC) 5", "(A) 3\n(B) 4\n(C) 5",
                                          "A. 3\nB. 4\nC. 5"])
def test_choice_statement_keeps_option_lines_in_each_language(language, label, option_lines):
    pack = f"## 6. Tasks\n### 6.1\n#### 6.1.1\nChoose.\n{option_lines}\n**{label}:** choice B of A B C\n"
    assert exercise_statement(pack, "6.1.1", language) == f"Choose.\n{option_lines}"


@pytest.mark.parametrize("language,label", [("de", "Schlüssel"), ("fr", "Clé"),
                                             ("en", "Key"), ("nl", "Sleutel")])
@pytest.mark.parametrize("strong", ["**", "__"])
def test_strong_emphasis_is_removed_from_exercise_and_choice_statements(language, label, strong):
    pack = (f"## 6. Tasks\n### 6.1\n#### 6.1.1\n{strong}Calculate 2+2.{strong}\n"
            f"**{label}:** number 4\n#### 6.1.2\n{strong}Choose:\n(A) 3\n(B) 4\n(C) 5{strong}\n"
            f"**{label}:** choice B of A B C\n")
    assert exercise_statement(pack, "6.1.1", language) == "Calculate 2+2."
    assert exercise_statement(pack, "6.1.2", language) == "Choose:\n(A) 3\n(B) 4\n(C) 5"


@pytest.mark.parametrize("language,label,answer", [("de", "Schlüssel", "Antwort"), ("fr", "Clé", "Réponse"),
                                                    ("en", "Key", "Answer"), ("nl", "Sleutel", "Antwoord")])
def test_strong_emphasis_cannot_hide_a_solution_label(language, label, answer):
    pack = (f"## 6. Tasks\n### 6.1\n#### 6.1.1\nCalculate. __{answer}: x = 4__\n"
            f"**{label}:** number 4\n")
    assert exercise_statement(pack, "6.1.1", language) is None


def test_removing_emphasis_preserves_unpaired_delimiters_inside_mathematics():
    pack = ("## 6. Tasks\n### 6.1\n#### 6.1.1\n**Calculate** x**2 + y**2 and x__1__ in context.\n"
            "**Key:** number 4\n")
    assert exercise_statement(pack, "6.1.1", "en") == "Calculate x**2 + y**2 and x__1__ in context."


@pytest.mark.parametrize("options", ["A) 3\nB) 4", "A) 3\nB) 4\nB) 5\nC) 6", "A) 3\nB) \nC) 5",
                                     "A) 3\nB) 4\nC) 5\nD) 6"])
def test_incomplete_or_ambiguous_choice_statement_is_unbindable(options):
    pack = f"## 6. Tasks\n### 6.1\n#### 6.1.1\nChoose.\n{options}\n**Key:** choice B of A B C\n"
    keys, issues = pack_keys(pack, "en", 6)
    assert not keys and [issue.code for issue in issues] == ["pack.key_choice_options"]
    assert exercise_statement(pack, "6.1.1", "en") is None


@pytest.mark.parametrize("language,label", [("fr", "Clé"), ("en", "Key"),
                                             ("nl", "Sleutel"), ("de", "Schlüssel")])
@pytest.mark.parametrize("options,key", [
    ("A category: north or south.", "choice North of North South"),
    ("(VeryLongLabel) north, (B) south", "choice VeryLongLabel of VeryLongLabel B"),
    ("(A) north, (B) south, (B) east", "choice B of A B"),
])
def test_invalid_choice_options_are_rejected_and_removed(language, label, options, key):
    from app.domain.messages.issues import issue_text

    pack = (f"## 6. Exercises\n#### 6.1.1\na) {options}\n**{label} a):** {key}\n"
            "## 7. Review\nNone.\n")
    keys, issues = pack_keys(pack, language, 6)
    assert not keys and [issue.code for issue in issues] == ["pack.key_choice_options"]
    assert issues[0].where == "exercice 6.1.1 a)"
    assert issue_text(issues[0], language) and "VeryLongLabel" not in issue_text(issues[0], language)
    cleaned, count = drop_invalid_keys(pack, language, issues, 7, 6)
    assert count == 1 and f"**{label} a):**" not in cleaned and "(6.1.1)" in cleaned


@pytest.mark.parametrize("language,label", [("fr", "Clé"), ("en", "Key"),
                                             ("nl", "Sleutel"), ("de", "Schlüssel")])
def test_labelled_choice_and_word_variants_are_valid(language, label):
    from app.domain.answers.check import check

    pack = (f"## 6. Exercises\n#### 6.1.1\na) Pick (A) north, (B) south.\n"
            f"**{label} a):** choice A of A B\n"
            f"b) Name the direction.\n**{label} b):** word north / northern\n")
    keys, issues = pack_keys(pack, language, 6)
    assert not issues and set(keys) == {"6.1.1 a)", "6.1.1 b)"}
    assert exercise_statement(pack, "6.1.1 a)", language) == "a) Pick (A) north, (B) south."
    assert check(keys["6.1.1 b)"].key, "northern", language).verdict == "correct"


@pytest.mark.parametrize("language,label,question,key,accepted,rejected", [
    ("de", "Schlüssel", "Zeitpunkt oder Zeitspanne?", "Zeitpunkte", ("Zeitpunkt", "Zeitpunkte"), ("Zeitspanne",)),
    ("de", "Schlüssel", "Wie viele Ecken?", "Ecke", ("Ecke", "Ecken"), ("Eckes",)),
    ("de", "Schlüssel", "Was ist ein Teil?", "Teiler", ("Teiler",), ("Teil",)),
    ("de", "Schlüssel", "Wie heißt das Objekt?", "Ecke", ("Ecke",), ("Ecken",)),
    ("en", "Key", "Is it a box?", "boxes", ("box", "boxes"), ("boxs",)),
    ("fr", "Clé", "Est-ce un bijou?", "bijoux", ("bijou", "bijoux"), ("bijous",)),
    ("nl", "Sleutel", "Is het een auto?", "auto's", ("auto", "auto's"), ("autos",)),
])
def test_word_key_adds_only_stated_plural_forms(language, label, question, key, accepted, rejected):
    from app.domain.answers.check import check

    pack = f"## 6. Exercises\n#### 6.1.1\n{question}\n**{label}:** word {key}\n"
    keys, issues = pack_keys(pack, language, 6)
    assert not issues and keys["6.1.1"].status == "material"
    for answer in accepted:
        verdict = check(keys["6.1.1"].key, answer, language)
        assert verdict.verdict == "correct" and verdict.basis == "material"
    for answer in rejected:
        assert check(keys["6.1.1"].key, answer, language).verdict == "incorrect"


def test_word_form_does_not_infer_dutch_consonant_doubling():
    from app.domain.answers.check import check

    # Known limit: a suffix alone cannot relate tijdstip to tijdstippen.
    pack = "## 6. Oefeningen\n#### 6.1.1\nIs het een tijdstip?\n**Sleutel:** word tijdstippen\n"
    keys, issues = pack_keys(pack, "nl", 6)
    assert not issues and check(keys["6.1.1"].key, "tijdstip", "nl").verdict == "incorrect"


@pytest.mark.parametrize("accents,expected", [("", "correct"), (" accents", "incorrect")])
def test_word_form_uses_key_accent_rule(accents, expected):
    from app.domain.answers.check import check

    pack = f"## 6. Exercices\n#### 6.1.1\nQuel est le cafe?\n**Clé:** word cafés{accents}\n"
    keys, issues = pack_keys(pack, "fr", 6)
    assert not issues and check(keys["6.1.1"].key, "cafe", "fr").verdict == expected


def test_word_form_does_not_extend_phrases_or_read_sibling_parts():
    from app.domain.answers.check import check

    pack = ("## 6. Aufgaben\n#### 6.1.1\nGemeinsame Frage.\na) Hier steht Ecke.\n"
            "b) Hier steht Ecken und roter Stern.\n**Schlüssel a):** word Ecken / roter Sterne\n")
    keys, issues = pack_keys(pack, "de", 6)
    assert not issues
    key = keys["6.1.1 a)"].key
    assert check(key, "Ecke", "de").verdict == "correct"
    assert check(key, "roter Stern", "de").verdict == "incorrect"


def test_word_form_ignores_sibling_part_and_stays_out_of_tool_output():
    import json
    from app.domain.answers.check import check
    from app.domain.progress import Progress
    from app.services.tools import registry
    from tests.fixtures.curricula import ctx_for

    pack = ("## 6. Aufgaben\n#### 6.1.1\nWas siehst du?\na) Beschreibe das Bild.\n"
            "b) Hier stehen Sterne.\n**Schlüssel a):** word Stern\n")
    keys, issues = pack_keys(pack, "de", 6)
    assert not issues and check(keys["6.1.1 a)"].key, "Sterne", "de").verdict == "incorrect"
    ctx = ctx_for()
    ctx.language, ctx.mode, ctx.chapter_id, ctx.course_id = "de", "parcours", "a" * 32, "b" * 32
    ctx.progress, ctx.presentation_section, ctx.pack, ctx.keys = Progress(active="exos"), "exos", pack, keys
    result = registry.execute("display_board", json.dumps({"card": {"kind": "exercise", "title": "T",
                              "statement": "x", "check": {"exercise": "6.1.1 a)"}}}), ctx)
    assert result.card.exercise_id and registry.output_of(result) == {"exercise_id": result.card.exercise_id}


def test_non_choice_subquestions_still_block_a_whole_statement():
    pack = "## 6. Tasks\n### 6.1\n#### 6.1.1\nCalculate.\nA) 3\nB) 4\n**Key:** number 3\n"
    assert exercise_statement(pack, "6.1.1", "en") is None


@pytest.mark.parametrize("language,label,answer", [("fr", "Clé", "Réponse"), ("en", "Key", "Answer"),
                                                    ("nl", "Sleutel", "Antwoord"), ("de", "Schlüssel", "Antwort")])
@pytest.mark.parametrize("parts", ["a) Convert 18 m.\nb) Convert 4 km.",
                                    "| a) 18 m | b) 4 km |\n| c) 2 m | d) 6 km |",
                                    "| a)18 m | b)4 km |",
                                    "| Item | Task |\n|---|---|\n| **a)** 18 m | b) 4 km |"])
def test_whole_exercise_key_is_rejected_for_subquestions(language, label, answer, parts):
    pack = (f"## 6. Exercises\n#### 6.1.1\nConvert the quantities.\n{parts}\n"
            f"**{answer}:** Example: 2 dm = 200 mm\n**{label}:** number 200 mm form unit\n"
            "## 7. Review\nNone.\n")
    keys, issues = pack_keys(pack, language, 6)
    assert not keys and [issue.code for issue in issues] == ["pack.key_statement"]
    assert exercise_statement(pack, "6.1.1", language) is None
    cleaned, count = drop_invalid_keys(pack, language, issues, 7, 6)
    assert count == 1 and f"**{label}:**" not in cleaned and "6.1.1" in cleaned


@pytest.mark.parametrize("language,label", [("fr", "Clé"), ("en", "Key"),
                                             ("nl", "Sleutel"), ("de", "Schlüssel")])
def test_missing_cut_statement_is_a_key_issue(language, label):
    pack = f"## 6. Exercises\n#### 6.1.1\n**{label}:** number 7\n"
    keys, issues = pack_keys(pack, language, 6)
    assert not keys and [issue.code for issue in issues] == ["pack.key_statement"]


def test_whole_choice_key_cannot_bind_table_with_subquestions():
    pack = ("## 6. Exercises\n#### 6.1.1\nChoose.\n"
            "| a) (A) red, (B) blue | b) (A) small, (B) large |\n"
            "**Key:** choice B of A B\n")
    keys, issues = pack_keys(pack, "en", 6)
    assert not keys and [issue.code for issue in issues] == ["pack.key_statement"]
    assert exercise_statement(pack, "6.1.1", "en") is None


@pytest.mark.parametrize("language,label,answer,method", [
    ("fr", "Clé", "Réponse", "Méthode"), ("en", "Key", "Answer", "Method"),
    ("nl", "Sleutel", "Antwoord", "Methode"), ("de", "Schlüssel", "Antwort", "Verfahren"),
])
@pytest.mark.parametrize("interleaved", [False, True])
def test_subquestions_keep_only_their_statement_and_bind(language, label, answer, method, interleaved):
    from app.domain.progress import Progress
    from app.services.tools import registry
    from tests.fixtures.curricula import ctx_for
    import json

    header = "## 6. Exercises\n### 6.1 Topic\n#### 6.1.2\nShared introduction.\n"
    first = "a) First question.\n"
    second = "b) Second question.\n"
    first_solution = f"**{method} a):** secret method A\nsecret continuation A\n**{answer} a):** secret answer A\n**{label} a):** number 7\n"
    second_solution = f"**{method} b):** secret method B\nsecret continuation B\n**{answer} b):** secret answer B\n**{label} b):** number 4 g\n"
    pack = header + (first + first_solution + second + second_solution if interleaved
                     else first + second + first_solution + second_solution)
    keys, issues = pack_keys(pack, language, 6)
    assert not issues and set(keys) == {"6.1.2 a)", "6.1.2 b)"}
    statement = exercise_statement(pack, "6.1.2 b)", language)
    assert exercise_statement(pack, "6.1.2 a)", language) == "Shared introduction.\na) First question."
    assert statement == "Shared introduction.\nb) Second question."
    assert "secret" not in statement and "First question" not in statement
    ctx = ctx_for()
    ctx.language, ctx.mode, ctx.chapter_id, ctx.course_id = language, "parcours", "a" * 32, "b" * 32
    ctx.progress, ctx.presentation_section, ctx.pack, ctx.keys = Progress(active="exos"), "exos", pack, keys
    result = registry.execute("display_board", json.dumps({"card": {"kind": "exercise", "title": "T", "statement": "x",
                              "check": {"exercise": "6.1.2 b)"}}}), ctx)
    assert result.card.exercise_id and result.card.statement == statement
    assert ctx.presentations[-1].binding == {"exercise": "6.1.2 b)"}


@pytest.mark.parametrize("language,label,answer,method", [
    ("fr", "Clé", "Réponse", "Méthode"), ("en", "Key", "Answer", "Method"),
    ("nl", "Sleutel", "Antwoord", "Methode"), ("de", "Schlüssel", "Antwort", "Verfahren"),
])
def test_figure_scan_resumes_at_next_part_but_ignores_previous_solution(language, label, answer, method):
    prefix = (f"## 6. Exercises\n### 6.1 Topic\n#### 6.1.2\nShared.\na) First.\n"
              f"**{method} a):** [[figure: solution only]]\n**{answer} a):** 7\n**{label} a):** number 7\n")
    suffix = f"\n**{answer} b):** 4\n**{label} b):** number 4\n"
    keys, issues = pack_keys(prefix + "b) Second." + suffix, language, 6)
    assert not issues and "6.1.2 b)" in keys
    keys, issues = pack_keys(prefix + "b) [[figure: required]]" + suffix, language, 6)
    assert "6.1.2 b)" not in keys and any(issue.code == "pack.key_figure" for issue in issues)


@pytest.mark.parametrize("language,label,stop", [
    ("fr", "Clé", "Méthode et réponse de la solution"),
    ("en", "Key", "Method and answer from the solution"),
    ("nl", "Sleutel", "Methode en antwoord uit de oplossing"),
    ("de", "Schlüssel", "Verfahren und Antwort aus der Lösung"),
])
def test_repeated_markers_in_solution_do_not_ambiguate_or_leak(language, label, stop):
    pack = (f"## 6. Exercises\n### 6.1\n#### 6.1.1 Example\n**Calculate.**\n"
            f"**a) 2+3**\n**b) 3+4**\n**{stop}:**\n"
            f"a) Secret solution A.\nb) Secret solution B.\n"
            f"**{label} a):** number 5\n**{label} b):** number 7\n")
    keys, issues = pack_keys(pack, language, 6)
    assert not issues and set(keys) == {"6.1.1 a)", "6.1.1 b)"}
    assert exercise_statement(pack, "6.1.1 a)", language) == "Calculate.\na) 2+3"
    assert exercise_statement(pack, "6.1.1 b)", language) == "Calculate.\nb) 3+4"
    duplicate = pack.replace("**b) 3+4**", "**a) 3+4**")
    keys, issues = pack_keys(duplicate, language, 6)
    assert "6.1.1 a)" not in keys
    assert any(issue.code == "pack.key_unreadable" and issue.where == "exercice 6.1.1 a)" for issue in issues)
    assert exercise_statement(duplicate, "6.1.1 a)", language) is None


@pytest.mark.parametrize("language,label,answer", [
    ("fr", "Clé", "Réponse"), ("en", "Key", "Answer"),
    ("nl", "Sleutel", "Antwoord"), ("de", "Schlüssel", "Antwort"),
])
@pytest.mark.parametrize("use_key_stop", [False, True])
def test_answer_and_key_stops_do_not_resume_at_solution_markers(language, label, answer, use_key_stop):
    stop = f"**{label} a):** number 5" if use_key_stop else f"**{answer}:**"
    pack = (f"## 6. Exercises\n#### 6.1.1\na) 2+3\nb) 3+4\n{stop}\n"
            f"a) Secret solution A.\nb) Secret solution B.\n"
            + (f"**{label} a):** number 5\n" if not use_key_stop else "")
            + f"**{label} b):** number 7\n")
    keys, issues = pack_keys(pack, language, 6)
    assert not issues and set(keys) == {"6.1.1 a)", "6.1.1 b)"}
    assert exercise_statement(pack, "6.1.1 a)", language) == "a) 2+3"
    assert exercise_statement(pack, "6.1.1 b)", language) == "b) 3+4"


@pytest.mark.parametrize("language,label,answer", [
    ("fr", "Clé", "Réponse"), ("en", "Key", "Answer"),
    ("nl", "Sleutel", "Antwoord"), ("de", "Schlüssel", "Antwort"),
])
def test_table_parts_do_not_include_solution_markers(language, label, answer):
    pack = (f"## 6. Exercises\n#### 6.1.1\n| a) 2+3 | b) 3+4 |\n"
            f"**{answer}:**\na) Secret solution A.\nb) Secret solution B.\n"
            f"**{label} a):** number 5\n")
    keys, issues = pack_keys(pack, language, 6)
    assert not issues and set(keys) == {"6.1.1 a)"}
    assert exercise_statement(pack, "6.1.1 a)", language) == "a) 2+3"


@pytest.mark.parametrize("rows", [
    "| Part | Calculation |\n|---|---|\n| a) | $12 : 4$ |\n| b) | $7 \\cdot 6$ |",
    "| Part | Part |\n|---|---|\n| a) $12 : 4$ | b) $7 \\cdot 6$ |",
])
def test_table_parts_are_cut_without_header_siblings_or_solutions(rows):
    pack = ("## 6. Aufgaben\n#### 6.1.1\n**Berechne.**\n" + rows + "\n"
            "**Antwort a):** 3\n**Antwort b):** 42\n"
            "**Schlüssel a):** number 3\n**Schlüssel b):** number 42\n")
    keys, issues = pack_keys(pack, "de", 6)
    assert not issues and set(keys) == {"6.1.1 a)", "6.1.1 b)"}
    assert exercise_statement(pack, "6.1.1 a)", "de") == "Berechne.\na) $12 : 4$"
    assert exercise_statement(pack, "6.1.1 b)", "de") == "Berechne.\nb) $7 \\cdot 6$"
    whole = pack + "**Schlüssel:** number 42\n"
    _, issues = pack_keys(whole, "de", 6)
    assert any(i.where == "exercice 6.1.1" and i.code == "pack.key_statement" for i in issues)


def test_table_cell_leaks_and_duplicate_parts_are_rejected():
    pack = ("## 6. Aufgaben\n#### 6.1.1\nBerechne.\n| a) 2+3 = 5 | b) 2+4 |\n"
            "**Antwort:** 5 und 6\n**Schlüssel a):** number 5\n**Schlüssel b):** number 6\n")
    keys, issues = pack_keys(pack, "de", 6)
    assert set(keys) == {"6.1.1 b)"}
    assert [(i.where, i.code) for i in issues] == [("exercice 6.1.1 a)", "pack.key_in_statement")]
    duplicate = pack.replace("b) 2+4", "a) 2+4")
    keys, issues = pack_keys(duplicate, "de", 6)
    assert "6.1.1 a)" not in keys and any(i.code == "pack.key_unreadable" for i in issues)


def test_solution_table_cannot_replace_or_extend_question_table():
    pack = ("## 6. Aufgaben\n#### 6.1.1\nBerechne.\n| a) 2+3 | b) 2+4 |\n"
            "**Antwort:**\n| a) 5 | b) 6 |\n"
            "**Schlüssel a):** number 5\n**Schlüssel b):** number 6\n")
    keys, issues = pack_keys(pack, "de", 6)
    assert not issues and set(keys) == {"6.1.1 a)", "6.1.1 b)"}
    assert exercise_statement(pack, "6.1.1 a)", "de") == "Berechne.\na) 2+3"
    assert exercise_statement(pack, "6.1.1 b)", "de") == "Berechne.\nb) 2+4"


@pytest.mark.parametrize("cell", [r"$|x|$", r"\(|x|\)", r"left \| right"])
def test_ambiguous_table_separators_are_not_bound(cell):
    pack = (f"## 6. Aufgaben\n#### 6.1.1\nBerechne.\n| a) {cell} | b) 2+4 |\n"
            "**Schlüssel a):** number 5\n")
    keys, issues = pack_keys(pack, "de", 6)
    assert not keys and [i.code for i in issues] == ["pack.key_unreadable"]


def test_table_part_binds_as_its_own_card():
    import json
    from app.domain.progress import Progress
    from app.services.tools import registry
    from tests.fixtures.curricula import ctx_for

    pack = ("## 6. Aufgaben\n#### 6.1.1\nBerechne.\n| Teil | Rechnung |\n|---|---|\n"
            "| a) | 12 : 4 |\n| b) | 7 · 6 |\n**Antwort a):** 3\n**Antwort b):** 42\n"
            "**Schlüssel a):** number 3\n**Schlüssel b):** number 42\n")
    keys, issues = pack_keys(pack, "de", 6)
    assert not issues
    ctx = ctx_for()
    ctx.language, ctx.mode, ctx.chapter_id, ctx.course_id = "de", "parcours", "a" * 32, "b" * 32
    ctx.progress, ctx.presentation_section, ctx.pack, ctx.keys = Progress(active="exos"), "exos", pack, keys
    result = registry.execute("display_board", json.dumps({"card": {"kind": "exercise", "title": "T",
                              "statement": "x", "check": {"exercise": "6.1.1 b)"}}}), ctx)
    assert result.card.exercise_id and result.card.statement == "Berechne.\nb) 7 · 6"
    assert ctx.presentations[-1].binding == {"exercise": "6.1.1 b)"}


def test_dropped_key_notes_are_grouped_and_not_repeated():
    pack = ("## 6. Aufgaben\n#### 6.1.1\na) 1+1\nb) 2+2\nc) 3+3\n"
            "**Schlüssel a):** number unlesbar\n**Schlüssel b):** number unlesbar\n"
            "**Schlüssel c):** number 6\n## 7. Prüfen\nKeine.\n")
    _, issues = pack_keys(pack, "de", 6)
    cleaned, count = drop_invalid_keys(pack, "de", issues, 7, 6)
    assert count == 2 and cleaned.count("Ungültige Schlüssel entfernt (6.1.1)") == 1
    assert "**Schlüssel c):** number 6" in cleaned
    later = cleaned.replace("number 6", "number unlesbar")
    _, issues = pack_keys(later, "de", 6)
    cleaned, count = drop_invalid_keys(later, "de", issues, 7, 6)
    assert count == 1 and cleaned.count("Ungültige Schlüssel entfernt (6.1.1)") == 1


@pytest.mark.parametrize("language,label,answer", [
    ("fr", "Clé", "Réponse"), ("en", "Key", "Answer"),
    ("nl", "Sleutel", "Antwoord"), ("de", "Schlüssel", "Antwort"),
])
def test_solution_markers_do_not_resume_until_next_unseen_part(language, label, answer):
    pack = (f"## 6. Exercises\n#### 6.1.1\na) First.\n**{answer} a):**\n"
            f"a) [[figure: solution]]\nc) Secret solution.\n"
            f"b) Second.\n**{answer} b):**\nb) Secret answer.\n"
            f"**{label} a):** number 5\n**{label} b):** number 7\n")
    keys, issues = pack_keys(pack, language, 6)
    assert not issues and set(keys) == {"6.1.1 a)", "6.1.1 b)"}
    assert exercise_statement(pack, "6.1.1 a)", language) == "a) First."
    assert exercise_statement(pack, "6.1.1 b)", language) == "b) Second."


@pytest.mark.parametrize("language,label,unknown,example", [
    ("fr", "Clé", "En notation du cours", "Exemple"),
    ("en", "Key", "In course notation", "Example"),
    ("nl", "Sleutel", "In cursusnotatie", "Voorbeeld"),
    ("de", "Schlüssel", "In Kursnotation", "Beispiel"),
])
def test_unknown_bold_heading_stops_and_known_example_remains(language, label, unknown, example):
    pack = (f"## 6. Exercises\n#### 6.1.1\n**{example}:** Calculate 2+3.\n"
            f"**{unknown}:** $5\\,\\mathrm{{g}}$.\n**{label}:** number 5\n")
    keys, issues = pack_keys(pack, language, 6)
    assert not issues and "6.1.1" in keys
    assert exercise_statement(pack, "6.1.1", language) == f"{example}: Calculate 2+3."
    assert exercise_statement(pack.replace(f"**{unknown}:**", f"**{unknown}**:"), "6.1.1", language) == f"{example}: Calculate 2+3."


@pytest.mark.parametrize("language,label,answer,unknown", [
    ("fr", "Clé", "Réponse", "En notation du cours"),
    ("en", "Key", "Answer", "In course notation"),
    ("nl", "Sleutel", "Antwoord", "In cursusnotatie"),
    ("de", "Schlüssel", "Antwort", "In Kursnotation"),
])
@pytest.mark.parametrize("interleaved", [False, True])
def test_unknown_heading_stops_subquestion_solution(language, label, answer, unknown, interleaved):
    first = f"a) 1+2\n**{answer} a):** 3\n**{label} a):** number 3\n"
    second = f"b) 2+4\n**{unknown}:** 6\n**{label} b):** number 6\n"
    pack = ("## 6. Exercises\n#### 6.1.1\n" + (first + second if interleaved else
            f"a) 1+2\nb) 2+4\n**{unknown}:** 6\na) 3\nb) 6\n**{label} a):** number 3\n**{label} b):** number 6\n"))
    keys, issues = pack_keys(pack, language, 6)
    assert not issues and set(keys) == {"6.1.1 a)", "6.1.1 b)"}
    assert exercise_statement(pack, "6.1.1 b)", language) == "b) 2+4"


@pytest.mark.parametrize("language,label", [("fr", "Clé"), ("en", "Key"), ("nl", "Sleutel"), ("de", "Schlüssel")])
@pytest.mark.parametrize("statement,ref", [("Value 5 appears in the stem.\na) Solve.", "6.1.1 a)"),
                                          ("Stem.\na) Contains $5\\,\\mathrm{g}$.", "6.1.1 a)"),
                                          ("Calculate 2+3; the number is 5.", "6.1.1")])
def test_key_value_in_card_refuses_binding_and_creates_review_note(language, label, statement, ref):
    suffix = " a)" if ref.endswith(" a)") else ""
    pack = f"## 6. Exercises\n#### 6.1.1\n{statement}\n**{label}{suffix}:** number 5\n## 7. Review\nNone.\n"
    keys, issues = pack_keys(pack, language, 6)
    assert ref not in keys and [issue.code for issue in issues] == ["pack.key_in_statement"]
    cleaned, count = drop_invalid_keys(pack, language, issues, 7, 6)
    assert count == 1 and f"**{label}{suffix}:**" not in cleaned and "(6.1.1)" in cleaned


@pytest.mark.parametrize("source,statement", [
    ("set {2; 3}", "Result is $\\{2; 3\\}$."),
    ("interval [2; 3]", "Result is [2; 3]."),
    ("point (2; 3)", "Result is (2; 3)."),
    ("expression x+2", "Result is $x + 2$."),
])
def test_structured_key_text_in_statement_is_refused(source, statement):
    pack = f"## 6. Exercises\n#### 6.1.1\n{statement}\n**Schlüssel:** {source}\n"
    keys, issues = pack_keys(pack, "de", 6)
    assert not keys and [issue.code for issue in issues] == ["pack.key_in_statement"]


@pytest.mark.parametrize("language,label,written,key", [
    ("de", "Schlüssel", r"$1\,\mathrm{234,5}$", "1234,5"),
    ("fr", "Clé", r"$1\,\text{234,5}$", "1234,5"),
    ("nl", "Sleutel", "1 234,5", "1234,5"),
    ("en", "Key", "1,234.5", "1234.5"),
])
def test_numeric_leak_uses_course_number_notation(language, label, written, key):
    pack = f"## 6. Exercises\n#### 6.1.1\nValue: {written}.\n**{label}:** number {key}\n"
    keys, issues = pack_keys(pack, language, 6)
    assert not keys and [issue.code for issue in issues] == ["pack.key_in_statement"]


@pytest.mark.parametrize("language,label,answer,data,notation", [
    ("fr", "Clé", "Réponse", "Horaire", "Notation du cours"),
    ("en", "Key", "Answer", "Timetable", "Course notation"),
    ("nl", "Sleutel", "Antwoord", "Dienstregeling", "Cursusnotatie"),
    ("de", "Schlüssel", "Antwort", "Fahrplan", "In Kursnotation"),
])
@pytest.mark.parametrize("heading_format", ["**{label}:**", "**{label}**:"])
def test_unknown_data_heading_stays_while_solution_heading_stops(language, label, answer, data, notation, heading_format):
    data_heading = heading_format.format(label=data)
    solution_heading = heading_format.format(label=notation)
    pack = (f"## 6. Exercises\n#### 6.1.1\nHow long?\n{data_heading}\n"
            f"09:03 to 09:26\n\n{solution_heading}\n23 min\n"
            f"**{answer}:** 23 min\n**{label}:** number 23 min\n")
    keys, issues = pack_keys(pack, language, 6)
    assert not issues and "6.1.1" in keys
    assert exercise_statement(pack, "6.1.1", language) == f"How long?\n{data}:\n09:03 to 09:26"


def test_multiple_data_headings_and_table_remain_on_the_card():
    pack = ("## 6. Aufgaben\n#### 6.1.1\nWelche Verbindung?\n"
            "**Verbindung 1:** ab 09:03, an 09:26\n"
            "**Verbindung 2:** ab 10:02, an 10:41\n"
            "**Angebote:**\n| Tarif | 2 € | 4 € |\n"
            "**Antwort:** 23 min\n**Schlüssel:** number 23 min\n")
    keys, issues = pack_keys(pack, "de", 6)
    assert not issues and "6.1.1" in keys
    assert exercise_statement(pack, "6.1.1", "de") == (
        "Welche Verbindung?\nVerbindung 1: ab 09:03, an 09:26\n"
        "Verbindung 2: ab 10:02, an 10:41\nAngebote:\n| Tarif | 2 € | 4 € |")


@pytest.mark.parametrize("question,key", [
    ("Gib 0,5 als Bruch an.", "1/2"),
    ("Schreibe 1/2 als Dezimalzahl.", "0,5"),
    ("Wandle 1 1/2 in einen unechten Bruch um.", "3/2"),
    ("Wandle 7 cm um.", "7 dm"),
    ("Berechne 7.", "7 cm"),
])
def test_numeric_key_allows_different_forms_or_units(question, key):
    pack = f"## 6. Aufgaben\n#### 6.1.1\n{question}\n**Schlüssel:** number {key}\n"
    keys, issues = pack_keys(pack, "de", 6)
    assert not issues and "6.1.1" in keys
    assert exercise_statement(pack, "6.1.1", "de") == question


@pytest.mark.parametrize("question,key", [
    ("24 Kinder, davon 12 Mädchen.", "12"),
    ("Berechne 7 · 1.", "7"),
    ("Hier stehen 1/2 und 3/2.", "1/2"),
    ("Hier stehen 1 1/2 und 2 1/2.", "1 1/2"),
    ("Ein Weg ist 7 cm lang.", "7 cm"),
])
def test_numeric_key_same_form_can_be_a_conservative_false_positive(question, key):
    # A matching given value can be incidental; rejecting the binding is the intended limit.
    pack = f"## 6. Aufgaben\n#### 6.1.1\n{question}\n**Schlüssel:** number {key}\n"
    keys, issues = pack_keys(pack, "de", 6)
    assert not keys and [issue.code for issue in issues] == ["pack.key_in_statement"]


@pytest.mark.parametrize("language,word", [("fr", "Rappel"), ("en", "Review"), ("nl", "Herhaling"), ("de", "Wiederholung")])
def test_review_label_is_indexed_and_not_in_statement(language, word):
    from app.domain.answers.keys import parse_pack
    key_word = {"fr": "Clé", "en": "Key", "nl": "Sleutel", "de": "Schlüssel"}[language]
    pack = f"## 6. Exercises\n### 6.1\n#### 6.1.2\n**{word}:** Recall this\nCalculate.\na) First.\nb) Second.\n**{key_word} b):** number 3\n"
    keys, labels, issues = parse_pack(pack, language, 6)
    assert not issues and labels == {"6.1.2": "Recall this"}
    statement = exercise_statement(pack, "6.1.2 b)", language, pack_key=keys["6.1.2 b)"])
    assert statement and "Second" in statement and "Recall this" not in statement


@pytest.mark.parametrize("line,code", [
    ("## 6. Exercises\n**Review:** Hi\n", "pack.label_outside"),
    ("## 6. Exercises\n#### 6.1.1\n**Review:** \n", "pack.label_length"),
    ("## 6. Exercises\n#### 6.1.1\nCalculate 2+2.\n**Key:** number 4\n**Review:** Late\n", "pack.label_position"),
    ("## 6. Exercises\n#### 6.1.1\n**Review:** " + "x" * 61 + "\n", "pack.label_length"),
    ("## 6. Exercises\n#### 6.1.1\n**Review:** One\n**Review:** Two\n", "pack.label_duplicate"),
])
def test_invalid_review_labels_and_removal(line, code):
    from app.domain.answers.keys import drop_invalid_labels, parse_pack
    _, _, issues = parse_pack(line, "en", 6)
    assert code in [issue.code for issue in issues]
    cleaned, count = drop_invalid_labels(line, "en", issues, 6)
    assert count and "**Review:**" not in cleaned
    assert not parse_pack(cleaned, "en", 6)[2]


@pytest.mark.parametrize("language,word,key", [("fr", "Rappel", "Clé"), ("de", "Wiederholung", "Schlüssel")])
def test_review_label_accepts_space_before_colon(language, word, key):
    from app.domain.answers.keys import parse_pack
    pack = f"## 6. Exercises\n#### 6.1.2\n**{word} :** Mark\nCalculate.\n**{key} :** number 3\n"
    keys, labels, issues = parse_pack(pack, language, 6)
    assert not issues and labels == {"6.1.2": "Mark"}
    statement = exercise_statement(pack, "6.1.2", language, pack_key=keys["6.1.2"])
    assert statement == "Calculate."
