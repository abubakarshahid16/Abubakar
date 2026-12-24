"""A chat comparison counts a value as "compared by code" only when both values are the same quantity (found on live, 15 Dec 2026:
an answer said "7 values compared by code" while the compared values were document numbers and voltage ratings the question did
not ask about, and the design pressures it did ask about, labelled in different words, were missed). Invented values only.

  Q1 a value after an identifier label (document number, tag, revision) is never counted unless the question asks about it;
  Q2 the values the AI pairs as one quantity, whatever words label them, are compared by code and marked "paired by the AI";
  Q3 an AI pair is dropped when a quote is not on its page, the value is not printed in its quote, it has no unit, it names
     fewer than two documents or it names an identifier; the drop is counted;
  Q4 the sentence names the pairs compared and the boundary: values outside the question's subject are listed, never counted;
  Q5 a plain number after a counting unit ("4 nos") is not a measurement;
  Q6 an AI pair's value, unit, gauge or absolute mark and limit are read from its QUOTE, never from the AI's value; a limit word
     after the value counts; only a label that is mainly an identifier is left out, and those left out are counted.
"""

from __future__ import annotations

import json
import time

from app import chat_documents_compare as cdc
from app import chat_presentation
from tests.test_wp009_chat_compare import (  # noqa: F401 - autouse fixture
    private_database,
    put,
)

QUESTION = "compare the design pressure of these documents"


def model(values: list | None = None):
    def generate(system: str, prompt: str):
        return json.dumps(
            {
                "agree": [],
                "differ": [],
                **({"values": values} if values is not None else {}),
            }
        ), "test-model"

    return generate


def pair(quantity: str, a: tuple[int, str, str], b: tuple[int, str, str]) -> dict:
    return {"quantity": quantity, "sources": [{"doc": "D1", "page": a[0], "quote": a[1], "value": a[2]},
                                              {"doc": "D2", "page": b[0], "quote": b[1], "value": b[2]}]}  # fmt: skip


def two_papers() -> frozenset:
    put(
        "za",
        {
            1: "Doc number ZQ 4410 mm\nRated voltage: 11 kV\nDesign pressure: 1600 kPag\nCorrosion allowance: 3 mm"
        },
    )
    put(
        "zb",
        {
            1: "Doc number ZQ 5520 mm\nRated voltage: 33 kV\nShell design pressure 2100 kPa g\nCorrosion allowance: 3 mm"
        },
    )
    return frozenset({"za", "zb"})


DESIGN = pair("design pressure", (1, "Design pressure: 1600 kPag", "1600 kPag"),
              (1, "Shell design pressure 2100 kPa g", "2100 kPa g"))  # fmt: skip


def rows(result: dict) -> dict[str, dict]:
    return {r["label"].lower(): r for r in result["document_comparison"]["values"]}


def test_q1_identifier_labels_are_never_compared_unless_asked():
    ids = two_papers()
    shown = rows(cdc.compare(QUESTION, ids, allowed_document_ids=ids, generate=model()))
    assert not any("doc number" in k for k in shown)
    asked = rows(
        cdc.compare(
            "compare the doc number of these",
            ids,
            allowed_document_ids=ids,
            generate=model(),
        )
    )
    assert (
        asked["doc number zq"]["status"] == "different"
    )  # the question names it: then it is compared
    assert cdc.is_identifier("tag", set()) and not cdc.is_identifier(
        "design pressure", set()
    )


def test_q2_the_ai_pairs_one_quantity_code_compares_it():
    ids = two_papers()
    result = cdc.compare(
        QUESTION, ids, allowed_document_ids=ids, generate=model([DESIGN])
    )
    row = rows(result)["design pressure"]
    assert row["status"] == "different" and row["paired"] == "ai"
    assert row["why"].startswith(cdc.PAIRED_BY_AI)
    assert {c["value"] for c in row["cells"]} == {"1600", "2100"}
    assert (
        result["document_comparison"]["values"][0]["label"] == "design pressure"
    )  # on the subject asked: first


def test_q3_an_ai_pair_that_does_not_stand_is_dropped_and_counted():
    ids = two_papers()
    bad = [
        pair("design pressure", (1, "Design pressure: 1900 kPag here", "1900 kPag"), (1, "Shell design pressure 2100 kPa g", "2100 kPa g")),
        pair("design pressure", (1, "Design pressure: 1600 kPag", "1700 kPag"), (1, "Shell design pressure 2100 kPa g", "2100 kPa g")),
        pair("doc number", (1, "Doc number ZQ 4410 mm", "4410 mm"), (1, "Doc number ZQ 5520 mm", "5520 mm")),
        pair("design pressure", (1, "Design pressure: 1600 kPag", "1600"), (1, "Corrosion allowance: 3 mm", "2100")),
        {"quantity": "design pressure", "sources": [{"doc": "D1", "page": 1, "quote": "Design pressure: 1600 kPag", "value": "1600 kPag"}]},
        "not a pair",
    ]  # fmt: skip
    result = cdc.compare(QUESTION, ids, allowed_document_ids=ids, generate=model(bad))
    assert not any(
        r.get("paired") == "ai" for r in result["document_comparison"]["values"]
    )
    assert result["document_comparison"]["pairs_removed"] == len(bad)
    assert any(
        n.startswith(f"{len(bad)} value pair(s) named by the AI were not compared")
        for n in result["notices"]
    )


def test_q4_the_sentence_names_the_pairs_and_counts_only_the_subject_asked():
    ids = two_papers()
    result = cdc.compare(
        QUESTION, ids, allowed_document_ids=ids, generate=model([DESIGN])
    )
    sentence = result["document_comparison"]["sentence"]
    assert (
        "1 value printed in both documents was compared by code (1 different, 0 the same): design pressure (different)"
        in sentence
    )
    assert (
        "2 other shared values not on the subject of the question are listed but not counted"
        in sentence
    )  # voltage, allowance
    assert "paired by the AI (1, to be checked)" in sentence
    assert result["document_comparison"]["values_compared"] == 1
    assert "1 value compared by code" in chat_presentation.used_line(result)
    # no subject named: every same-quantity row counts, identifiers still never
    plain = cdc.compare(
        "compare these documents",
        ids,
        allowed_document_ids=ids,
        generate=model([DESIGN]),
    )
    assert (
        plain["document_comparison"]["values_compared"] == 3
    )  # voltage, allowance, design pressure


def test_q4_a_pair_code_already_holds_is_not_repeated():
    ids = two_papers()
    same = pair(
        "corrosion allowance",
        (1, "Corrosion allowance: 3 mm", "3 mm"),
        (1, "Corrosion allowance: 3 mm", "3 mm"),
    )
    shown = cdc.compare(
        "compare these documents", ids, allowed_document_ids=ids, generate=model([same])
    )["document_comparison"]
    assert (
        sum(1 for r in shown["values"] if r["label"].lower() == "corrosion allowance")
        == 1
    )


def test_q5_a_counting_unit_is_not_a_measurement_and_the_unit_check_is_linear():
    assert (
        not cdc._measured_unit("nos")
        and not cdc._measured_unit("No.")
        and not cdc._measured_unit("-")
    )
    assert cdc._measured_unit("kPag") and cdc._measured_unit("%")
    for text in (
        " " * 50_000 + "x",
        "," * 50_000,
        "16 bar" + " " * 50_000 + "x",
        "16 bar (" + " " * 50_000 + "x",
    ):
        started = time.process_time()
        cdc._measure(text)
        cdc._measured_unit(text)
        cdc.is_identifier("doc " + "zq " * 20_000, set())
        assert time.process_time() - started < 0.1


def test_q5_a_plain_number_after_a_counting_unit_is_never_compared():
    def cell(value: str, unit: str) -> dict:
        return {"key": "spare seals", "label": "Spare seals", "value": value, "unit": unit, "normalized_value": None,
                "normalized_unit": None, "reference": None, "limit": None, "page": 1, "quote": "q", "source": "datasheet field"}  # fmt: skip

    counted = cdc.compare_values({"za": [cell("4", "nos")], "zb": [cell("6", "nos")]})
    assert counted[0]["status"] == "cannot_compare"
    measured = cdc.compare_values(
        {"za": [cell("4", "ZQunit")], "zb": [cell("6", "ZQunit")]}
    )
    assert (
        measured[0]["status"] == "different"
    )  # an unknown unit printed alike in both is still compared


_RUN = iter(range(1000))


def three(quote_a: str, value_a: str, quote_b: str, value_b: str) -> dict:
    n = next(_RUN)
    a, b = f"qa{n}", f"qb{n}"
    put(a, {1: f"Inlet data. {quote_a} for the ZQ unit."})
    put(b, {1: f"Inlet data. {quote_b} for the ZQ unit."})
    ids = frozenset({a, b})
    result = cdc.compare(
        QUESTION,
        ids,
        allowed_document_ids=ids,
        generate=model(
            [pair("design pressure", (1, quote_a, value_a), (1, quote_b, value_b))]
        ),
    )
    return result["document_comparison"]


def ai_row(shown: dict) -> dict:
    return next(r for r in shown["values"] if r.get("paired") == "ai")


def test_q6_the_value_is_read_from_the_quote_never_from_the_ai():
    # different labels, so only the AI's pairing can join them; the AI's own "16 bar g" / "16 bar(g)" is never believed
    row = ai_row(
        three(
            "Shell pressure 16 bar abs at inlet",
            "16 bar g",
            "Design pressure 16 barg",
            "16 barg",
        )
    )
    assert row["status"] == "cannot_compare" and "gauge and absolute" in row["why"]
    row = ai_row(
        three(
            "Shell pressure 16 bar", "16 bar(g)", "Design pressure 16 barg", "16 barg"
        )
    )
    assert (
        row["status"] == "cannot_compare" and "not stated in every paper" in row["why"]
    )
    for quote_a, value_a in (
        ("Shell pressure 16 barg at 38 degC", "38 barg"),
        ("Shell pressure 16 barg and 232 psig", "16 psig"),
        ("Shell pressure 16 barg", "17 barg"),
    ):
        shown = three(quote_a, value_a, "Design pressure 18 barg", "18 barg")
        assert not any(r.get("paired") == "ai" for r in shown["values"]), quote_a
        assert shown["pairs_removed"] == 1, quote_a


def test_q6_a_limit_word_after_the_value_counts_for_both_kinds_of_row():
    put("za", {1: "Design pressure 16 barg max"})
    put("zb", {1: "Design pressure 16 barg min"})
    ids = frozenset({"za", "zb"})
    row = rows(cdc.compare(QUESTION, ids, allowed_document_ids=ids, generate=model()))[
        "design pressure"
    ]
    assert row["status"] == "cannot_compare" and "limit" in row["why"]
    paired = three(
        "Shell pressure 16 barg max",
        "16 barg",
        "Design pressure 16 barg min",
        "16 barg",
    )["values"]
    assert [r["status"] for r in paired if r.get("paired") == "ai"] == [
        "cannot_compare"
    ]


def test_q6_only_a_mainly_identifier_label_is_left_out_and_counted():
    for key in (
        "standard flow rate",
        "sheet thickness",
        "no load current",
        "design code pressure",
        "note 2 maximum temperature",
    ):
        assert not cdc.is_identifier(key, set()), key
    for key in ("doc number zq", "tag", "drawing no", "revision", "item 3"):
        assert cdc.is_identifier(key, set()), key
    ids = two_papers()
    shown = cdc.compare(QUESTION, ids, allowed_document_ids=ids, generate=model())[
        "document_comparison"
    ]
    assert shown["identifiers_not_compared"] == 1
    assert (
        "1 shared value after a document number, tag or revision label was not compared"
        in shown["sentence"]
    )


def test_q7_a_range_or_list_is_never_one_value():
    put("za", {1: "Design pressure 10 to 16 barg\nTest pressure 20 / 16 barg"})
    put("zb", {1: "Design pressure 16 barg\nTest pressure 16 barg"})
    ids = frozenset({"za", "zb"})
    shown = cdc.compare(QUESTION, ids, allowed_document_ids=ids, generate=model())
    assert not any(
        r["status"] == "same" for r in shown["document_comparison"]["values"]
    )
    assert shown["document_comparison"]["ranges_not_compared"] == 2
    assert any(
        n.startswith("2 value(s) printed as a range or a list")
        for n in shown["notices"]
    )
    paired = three(
        "Shell pressure 10 to 16 barg", "16 barg", "Design pressure 16 barg", "16 barg"
    )
    assert (
        not any(r.get("paired") == "ai" for r in paired["values"])
        and paired["pairs_removed"] == 1
    )


def test_q7_the_mark_and_limit_are_read_from_the_whole_page_line_of_the_quote():
    n = next(_RUN)
    put(f"la{n}", {1: "Inlet data. Shell pressure 16 bar abs max at inlet, see note."})
    put(f"lb{n}", {1: "Inlet data. Design pressure 16 bar for the ZQ unit."})
    ids = frozenset({f"la{n}", f"lb{n}"})
    values = [
        pair(
            "design pressure",
            (1, "Shell pressure 16 bar", "16 bar"),
            (1, "Design pressure 16 bar", "16 bar"),
        )
    ]
    row = ai_row(
        cdc.compare(QUESTION, ids, allowed_document_ids=ids, generate=model(values))[
            "document_comparison"
        ]
    )
    assert (
        row["status"] == "cannot_compare"
    )  # absolute, maximum on the page line: never "same" as a plain 16 bar


def test_q7_the_range_and_line_reads_are_linear():
    for text in (" " * 50_000 + "x", "1" + " " * 50_000 + "x", "," * 50_000):
        started = time.perf_counter()
        cdc._measure(
            "Design pressure 16 barg", context=text + " Design pressure 16 barg"
        )
        cdc._line_of("Design pressure 16 barg", text)
        cdc.values_on_page(1, text, [])
        assert time.perf_counter() - started < 0.2
