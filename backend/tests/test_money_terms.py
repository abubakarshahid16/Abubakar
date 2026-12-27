"""Money and risk (`money_terms`, `/api/money`). An invented contract with invented figures.

  M1 every sum follows from the price and the percentages, step by step, and stops at the contract's limit;
  M2 a term whose words are not on its page, whose figure or unit is not in its words, or whose paper has a newer revision, is not shown
     and is counted; without a proven price nothing is shown;
  M3 only who may open the papers sees the terms; missing papers are named to an administrator only;
  M5 a file with broken entries never breaks the page;
  M4 the reading has its own place beside the day's, and names the papers its words were found in.
"""

from __future__ import annotations

import contextlib
import json
from datetime import date

import pytest

from app import assistant_today, chat_analyst, chat_continuation, db, money_terms
from app.access import AccessScope
from app.config import settings
from tests.test_assistant_today import (  # noqa: F401 - its fixture and stand-in
    client,
    says,
)
from tests.test_chat_analyst import (  # noqa: F401 - its fixtures
    SAID,
    _doc,
    ready,
    storage,
)

TODAY = date(2026, 3, 10)
WORDS = {
    "price": ("The Contract Price is US$ 10,000,000 for the whole widget plant.", 10_000_000),
    "delay_rates": ("one tenth percent (0.1%) for each week from week 1 to week 4.", {"from_week": 1, "to_week": 4, "percent": 0.1}),
    "delay_cap": ("The reduction shall not exceed one percent (1%) of the Contract Price.", 1),
    "bond": ("a bond of four percent (4%) of the Contract Price is handed over.", 4),
    "claim_notice_days": ("gives notice in writing within twenty-one (21) days of the event.", 21),
    "conflict_days": ("reports conflicts within sixty (60) days from the start.", 60),
    "start": ("The work starts on 3 October 2025 as agreed by both.", "2025-10-03"),
}
STEP2 = "two tenths percent (0.2%) for each week after week 4."
ALL = frozenset({"widget"})


@pytest.fixture
def fresh(monkeypatch, ready):  # noqa: F811
    for about in (assistant_today.TODAY, money_terms.READING):
        monkeypatch.setattr(about, "running", None)
        monkeypatch.setattr(about, "failed", None)
    monkeypatch.setattr(chat_continuation, "current_app_turn", lambda: chat_continuation.AppTurn(frozenset({"spec"}), 0, contextlib.ExitStack()))


@pytest.fixture
def contract(fresh, storage, monkeypatch, tmp_path):  # noqa: F811
    _doc("widget", "SCHEDULE A - Widget terms - Rev 02.pdf", " ".join([*(w for w, _v in WORDS.values()), STEP2]), role="CONTRACT_DOCUMENT", number="INV-WIDGET-A")
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    items = [item(k) for k in WORDS] + [item("delay_rates", quote=STEP2, value={"from_week": 5, "to_week": None, "percent": 0.2})]
    write(tmp_path, items)
    return items


def item(key, **over):
    quote, value = WORDS[key]
    return {"key": key, "document_id": "widget", "page": 1, "clause": "A 1", "quote": quote, "value": value} | over


def write(folder, items):
    (folder / money_terms.FILE).write_text(json.dumps({"read_on": "2026-03-01", "items": items}), encoding="utf-8")


@pytest.mark.parametrize("words, blank", (
    ("In return COMPANY pays CONTRACTOR the total Contract Price, being US$ ________ (United States Dollars ________).", True), ("CONTRACT PRICE\nLump sum for all work: ________ US Dollars (US$          )", True),
    ("The Contract Price is US$ 9,000,000. A later sum of US$ ______ may be added to the Contract Price.", False), ("The Contract Price is paid monthly. Signed ______ for COMPANY", False), ("A bond of US$ ______ is handed over.", False),
    ("The Contract Price is United States Dollars ________ (US$ ). 3.2 It stands for one hundred percent of the WORK.", True),
    ("Breakdown of the Contract Price: Item, Description, Price (US$), Remarks", False),
    ("The bond equals ten percent (10%) of the Contract Price, namely US$ ________.", False), ("The Contract Price is increased by US$ ________.", False),
    ("The Contract Price stands in Schedule C. The daily rate for a foreman is US$ ______ per day.", False), ('COMPANY pays US$ 9,500,000 (the "Contract Price"). Optional work: US$ ______.', False),
    ("Revised Contract Price: see the form. Bond sum in Contract Price currency, for the guarantee: US$ ______", False),
    ("Change in the Contract Price: US$ ______", False), ("Effect on Contract Price: US$ ______", False), ("Ten percent (10%) of the total Lump Sum Contract Price, US$ ______", False),
    ("Balance of the Contract Price: US$ ______", False), ("Revised Contract Price: US$ ______", False), ("The Contract Price is defined in Schedule B; the mobilization fee is US$ ______", False),
    ("The Contract Price includes a training fee of US$ ______", False), ("Contract Price Breakdown 1. Engineering US$ ______", False),
    ("Sub-contract Price: US$ ______", False),
    ("The Contract Price of US$ ______ was nine million.", False), ("The Contract Price stands in Schedule C.", False),
))  # fmt: skip
def test_a_blank_contract_price_is_known_by_its_currency_and_not_by_its_first_words(contract, words, blank):
    _doc("form", "FORM.pdf", words, role="CONTRACT_DOCUMENT", number="INV-FORM")
    assert money_terms.unfilled("form", 10_000_000) is blank


@pytest.mark.parametrize("price, written", ((9_876_543.75, "US$ 9,876,543.75"), (9_876_543.0, "US$ 9 876 543"), (9_876_543.0, "US$ 9.876.543"), (10_000_000.0, "US$ 10 million"), (9_876_543.0, "US$ 9876543")))
def test_a_price_that_stands_elsewhere_in_the_paper_is_no_blank(contract, price, written):
    words = f"The Contract Price is US$ ________ as set out below. {'More words of the form. ' * 20} SCHEDULE. TOTAL LUMP SUM "
    _doc("far", "FAR.pdf", words + written, role="CONTRACT_DOCUMENT", number="INV-FAR")
    _doc("none", "NONE.pdf", words, role="CONTRACT_DOCUMENT", number="INV-NONE")
    assert not money_terms.unfilled("far", price) and money_terms.unfilled("none", price)


def test_a_ticked_copy_without_the_price_names_the_copy_that_gives_it(contract):
    blank = WORDS["price"][0].replace("10,000,000", "__________")
    _doc("blank", "SCHEDULE A - blank copy.pdf", blank, role="CONTRACT_DOCUMENT", number="INV-WIDGET-B")
    _doc("other", "PUMP LIST.pdf", "A list of pumps.", role="CONTRACT_DOCUMENT", number="INV-WIDGET-C")

    def ticked(*ids, question="what is the price", readable=("widget", "blank", "other")):
        run = lambda *a, **k: chat_analyst.claude_session.Answer(text=json.dumps(SAID | {"against": "Little."}), ended=chat_analyst.claude_session.FINISHED)  # noqa: E731
        out = chat_analyst.answer(question, user_id="u1", is_admin=False, allowed=frozenset(readable), picked=ids, run=run)
        return out["analysis"]["against"], out["context_document_ids"]

    for n, words in enumerate(("US$ 9,000,000 for the widget plant.", "US$ 10 000 000 for the plant.", "US$ 10.000.000 for the plant.", "ten million dollars (US$ ______).", "stated elsewhere.", "as set out below. Lump sum US$ 9,000,000. Signed ______", "stated in the form. Signed ______", "US$ ______ . 9 000 000", "stated in Appendix C\nCompany: ____ Contractor: ____", "as agreed; signed by ______", "the amount in the form of tender ....... page 12")):
        _doc(f"old{n}", f"SCHEDULE A - {n}.pdf", f"The Contract Price is {words}", role="CONTRACT_DOCUMENT", number=f"INV-WIDGET-O{n}")
        assert ticked(f"old{n}", readable=("widget", f"old{n}"))[0] == "Little."  # another price, or the same one written otherwise, is no blank
    for n, words in enumerate(("______ United States Dollars (US$      ).", "United States Dollars ______ (US$ ____).", "the sum of US$ [\u25cf].")):
        _doc(f"empty{n}", f"SCHEDULE A - empty {n}.pdf", f"The Contract Price is {words}", role="CONTRACT_DOCUMENT", number=f"INV-WIDGET-E{n}")
        assert "gives no sum beside the words \"contract price\"" in ticked(f"empty{n}", readable=("widget", f"empty{n}"))[0], words
    said, behind = ticked("blank", "other")
    assert said.startswith("Little. \"") and "which you ticked, gives no sum beside the words \"contract price\". " in said and "Rev 02.pdf\", page 1." in said and "10,000,000" not in said and "widget" in behind
    for ids, over in ((("widget", "blank"), {}), (("other",), {}), (("blank",), {"readable": ("blank",)}), (("blank",), {"question": "what is the flange rating"})):
        said, behind = ticked(*ids, **over)
        assert said == "Little." and ("widget" in behind) == ("widget" in ids)


def shown(ids=ALL):
    return money_terms.terms(AccessScope(user_id="u1", allowed_document_ids=ids), TODAY)


def test_m1_every_sum_can_be_worked_out_again(contract):
    got = shown()
    assert got["price_usd"] == 10_000_000 and got["unproven"] == 0
    assert [(h["id"], h["usd"]) for h in got["held"]] == [("bond", 400_000), ("delay", 100_000)]
    late = got["late"]
    assert [(s["from_week"], s["to_week"], round(s["week_usd"]), round(s["sum_percent"], 6), round(s["sum_usd"])) for s in late["steps"]] == [(1, 4, 10_000, 0.4, 40_000), (5, 7, 20_000, 1.0, 100_000)]
    assert late["cap_week"] == 7 and late["cap_usd"] == 100_000 and [(p["weeks"], round(p["usd"])) for p in late["points"]] == [(4, 40_000), (7, 100_000)]
    assert [(d["id"], d["day"], d["left"]) for d in got["days"]] == [("conflicts", "2025-12-02", -98)]
    assert got["limits"][0]["days"] == 21 and got["start"]["day"] == "2025-10-03"


def test_m1_the_last_week_never_goes_over_the_limit():
    steps = [{"document_id": "d", "name": "n", "page": 1, "clause": "A", "quote": "w", "value": v} for v in ({"from_week": 1, "to_week": 2, "percent": 0.3}, {"from_week": 3, "to_week": None, "percent": 0.4})]
    late = money_terms._late(1000, steps, 1.1)
    assert late["cap_week"] == 4 and [round(s["sum_percent"], 6) for s in late["steps"]] == [0.6, 1.1] and round(late["points"][-1]["usd"], 6) == 11
    assert money_terms._late(1000, steps, 0.6)["cap_week"] == 2  # reached exactly at the end of a step: no step of nothing follows


@pytest.mark.parametrize("second", ({"from_week": 6, "to_week": None, "percent": 0.2}, {"from_week": 4, "to_week": None, "percent": 0.2}, {"from_week": 5, "to_week": 9, "percent": 0.01}))
def test_m1_steps_with_a_gap_or_without_an_end_give_no_sum(contract, tmp_path, second):
    write(tmp_path, contract[:-1] + [contract[-1] | {"value": second, "quote": STEP2 if second["percent"] == 0.2 else WORDS["delay_rates"][0]}])
    assert shown()["late"] is None


@pytest.mark.parametrize("over", ({"quote": "a bond of four percent (4%) of all is given."}, {"value": 3}, {"page": 2}, {"document_id": None}, {"quote": "US$ 10,000,000 for the whole widget plant.", "value": 10_000_000}))
def test_m2_a_term_that_is_not_proven_is_left_out_and_counted(contract, tmp_path, over):
    write(tmp_path, [i | over if i["key"] == "bond" else i for i in contract])
    got = shown()
    assert "bond" not in [h["id"] for h in got["held"]] and got["unproven"] == (0 if over.get("document_id", 1) is None else 1)


def test_m2_what_a_term_means_is_shown_only_while_every_passage_it_rests_on_stands(contract, tmp_path):
    means = {"happens": " The contractor  reports. ", "for_us": "Later it pays itself.", "do": "", "price": "no such field", "proof": [{"page": 1, "quote": WORDS["conflict_days"][0]}]}

    def said(m):
        write(tmp_path, [item("price"), item("start"), item("conflict_days", means=m)])
        return shown()["days"][0]["means"]

    assert said(means) == {"happens": "The contractor reports.", "for_us": "Later it pays itself."}
    for bad in ([], None, [{"page": 1, "quote": "words that stand on no page"}], [*means["proof"], {"page": 9, "quote": WORDS["conflict_days"][0]}], [{"page": 1, "quote": " "}], [{"page": 1, "quote": "."}], [{"page": 10**30, "quote": WORDS["conflict_days"][0]}], ["x"]):
        assert said(means | {"proof": bad}) is None
    assert said("text") is None and shown()["days"]  # the day itself stands all the same


def test_m2_no_price_no_sums(contract, tmp_path):
    write(tmp_path, [i | {"value": 100_000_000} if i["key"] == "price" else i for i in contract])
    assert shown() is None
    write(tmp_path, [*contract, item("price")])  # two answers to one question prove neither
    assert shown() is None
    (tmp_path / money_terms.FILE).write_text("not a file of terms", encoding="utf-8")
    assert shown() is None


def test_m2_a_newer_revision_takes_the_terms_away(contract):
    text = " ".join(w for w, _v in WORDS.values())
    _doc("widget3", "SCHEDULE A - Widget terms - Rev 03.pdf", text, role="CONTRACT_DOCUMENT", number="INV-WIDGET-A")
    assert shown() is None  # nothing says yet which one is newer
    with db.connect() as conn:
        conn.execute("UPDATE document_classification SET revision=CASE document_id WHEN 'widget' THEN '02' ELSE '03' END WHERE document_id IN ('widget', 'widget3')")
    assert shown() is None  # also for a person who may not open the newer one


P, D, U, A = money_terms._PERCENT, money_terms._DAYS, money_terms._USD, money_terms._DAY


@pytest.mark.parametrize("quote,value,unit,good", (
    ("not more than 15% of it", 5, P, False), ("at 0.35% a week", 0.35, P, True), ("at 0.35% a week", 35, P, False), ("of seven percent (7%) of", 7, P, True), ("or 7 per cent", 7, P, True), ("five percent", 5, P, False),
    ("four tenths percent (0.4%)", 4, P, False), ("four tenths percent (0.4%)", 0.4, P, True), ("one tenth of one percent (0.1%)", 1, P, False), ("one tenth of one percent (0.1%)", 0.1, P, True), ("within 5 weeks at ten percent", 5, P, False),
    ("at 5 1/2 %", 2, P, False), ("at 5 1/2 %", 5, P, False), ("2 % of the price", 2, P, False), ("zero point 5 percent", 5, P, False), ("at 0. 5%", 5, P, False), ("a bond of 5 to 10% of it", 10, P, False), ("within 14 or 21 days", 21, D, False), ("within 2 months and 21 days", 21, D, False), ("within 2 months plus 21 days", 21, D, False), ("five to ten percent (10%)", 10, P, False), ("6% of each invoice, at most 8%", 8, P, False), ("the cap is 8% (8 %)", 8, P, True),
    ("one hundred and thirty (130) days", 30, D, False), ("one hundred and thirty (130) days", 130, D, True), ("within thirty days", 30, D, False), ("only 30 units and 4 days", 30, D, False), ("within 1,234 days", 1234, D, True), ("38 End Within 1234 Days NOTE", 1234, D, True),
    ("ten (10) working days", 10, D, False), ("within 10 days (working days)", 10, D, False), ("ten (10) calendar days", 10, D, True), ("day 1,2340", 1234, D, False), ("in 1 130 days", 130, D, False), ("30 days after", 30, D, False),
    ("for US$ 10,000,000 in all", 10_000_000, U, True), ("Ten Million (US $ 10,000,000)", 10_000_000, U, True), ("of US$ 10 million", 10, U, False), ("of US$ 10,000,000.50 in all", 10_000_000, U, False), ("of US$ 10,000,000.50 in all", 10_000_000.5, U, True),
    ("10,000,000 pipes for US$ 5 each", 10_000_000, U, False), ("in USD 12,345.67, paid", 12345.67, U, True), ("The Contract Price is US$ 10,000,", 10_000, U, False), ("price is US$ 10.", 10, U, False), ("price is US$ 10", 10, U, False),
    ("on 3 October 2025", "2025-10-03", A, True), ("on the 3rd of October, 2025.", "2025-10-03", A, True), ("October 3, 2025", "2025-10-03", A, True), ("03-Oct-2025", "2025-10-03", A, True), ("on 13 October 2025", "2025-10-03", A, False), ("signed on 3 October 2025, the work starts on 3 December 2025", "2025-10-03", A, False), ("signed on 3 October 2025, starts on the 5th day of November 2025", "2025-10-03", A, False), ("signed on 3 October 2025, starts on 05/11/2025", "2025-10-03", A, False), ("signed 5 March, effective 6 March 2026", "2026-03-06", A, False),
    ("signed Sept 5, 2026 and effective 6 October 2026", "2026-10-06", A, False), ("4 or 5 March 2026", "2026-03-05", A, False), ("starts, as may be agreed, for Package 3 on 5 March 2026", "2026-03-05", A, True), ("starts thirty (30) days after 3 October 2025", "2025-10-03", A, False), ("starts one (1) year after 3 October 2025", "2025-10-03", A, False), ("signed on 3 October 2025, starts on the first day of the following month", "2025-10-03", A, False), ("on 1 3 October 2025", "2025-10-03", A, False), ("on 3 October 2026", "2025-10-03", A, False),
    ("letter 3 of 5 October 2025", "2025-10-03", A, False), ("3 May 2025 and October 2025", "2025-10-03", A, False), ("03/10/2025", "2025-10-03", A, False),
))  # fmt: skip
def test_m2_a_figure_must_stand_beside_its_unit(quote, value, unit, good):
    assert money_terms.says(quote, value, unit) is good


@pytest.mark.parametrize("quote,span", (
    ("In the first four (4) weeks it is late", (1, 4)), ("in weeks five (5) to nine (9)", (5, 9)), ("In weeks after the first nine (9) weeks:", (10, None)), ("from week 1 to week 4.", (1, 4)), ("for each week after week 4.", (5, None)),
    ("an amount for each week it is late", None), ("the first 4 weeks and weeks after week 9", None), ("within 4 weeks", None), ("a week, payable after 4 weeks", None), ("beyond the first nine (9) weeks", None), ("each week after week 4 up to week 12", None), ("each of the next two (2) weeks after the first four (4) weeks", None), ("for weeks after week 4, for a further two (2) weeks", None), ("two (2) weeks after week 4", None), ("for each week after week 4 and ending with week six (6).", None), ("for each of the two weeks after the first four (4) weeks.", None), ("for each week after week four (4), for two (2) weeks.", None), ("for weeks after week 4, limited to one month", None), ("for the next six weeks, 0.2% for each week after week 4", None), ("up to week ten (10), 0.2% for each week after week 4", None), ("for the week after week 4", None),
))  # fmt: skip
def test_m2_the_weeks_of_a_rate_must_be_named(quote, span):
    assert money_terms._span(quote) == span


def test_m2_a_rate_whose_weeks_are_not_proven_gives_no_sum(contract, tmp_path):
    bare = item("delay_rates", quote="two tenths percent (0.2%) for each week", value={"from_week": 5, "to_week": None, "percent": 0.2})
    write(tmp_path, [*contract[:-1], bare])
    assert shown()["late"] is None and shown()["unproven"] == 1
    write(tmp_path, [*contract[:-1], bare | {"weeks": {"page": 1, "quote": "for each week after week 4."}}])
    assert shown()["late"]["cap_week"] == 7 and shown()["unproven"] == 0
    write(tmp_path, [*contract[:-1], bare | {"weeks": {"page": 1, "quote": "for each week after week 9."}}])  # not on the page
    assert shown()["late"] is None


@pytest.mark.parametrize("words", ("two tenths percent (0.2%) per day for each week after week 4.", "two tenths percent (0.2%) per month for weeks after week 4.", "two tenths percent (0.2%) per\nday for each week after week 4.", "two tenths percent (0.2%) per working day for each week after week 4."))
def test_m2_a_rate_for_a_day_or_a_month_is_none_for_a_week(contract, tmp_path, words):
    _doc("day", "Widget letter.pdf", words)
    write(tmp_path, [*contract[:-1], contract[-1] | {"document_id": "day", "quote": words}])
    got = shown(ALL | {"day"})
    assert got["late"] is None and got["unproven"] == 1


def test_m2_a_quote_is_no_piece_of_a_longer_number():
    assert not money_terms._on_page("5% of the price", "the cap is 15% of the price")
    assert not money_terms._on_page("a price of US$ 1,000", "a price of US$ 1,000,000 in all")
    assert money_terms._on_page("5% of the price", "the cap is\n5% of the\nprice") and money_terms._on_page("a price of US$ 1,000", "a price of US$ 1,000.")


def test_m2_a_clause_is_named_only_where_its_number_stands(contract, tmp_path):
    assert shown()["price_at"]["clause"] == ""  # "A 1" stands nowhere on the page
    _doc("w24", "Widget terms.pdf", "7.2 Bond " + WORDS["bond"][0] + WORDS["price"][0])
    write(tmp_path, [item("price", clause="A 7.2", document_id="w24"), item("bond", clause="A 2.2", document_id="w24")])
    got = shown(frozenset({"w24"}))
    assert got["price_at"]["clause"] == "A 7.2" and got["held"][0]["at"]["clause"] == ""


@pytest.mark.parametrize("bad", ({"clause": None}, {"key": ["bond"]}, {"value": True}, {"value": float("inf")}, {"value": "3"}, {"value": [3]}, {"quote": None}, {"quote": ""}, {"page": "1"}, {"page": None}, {"document_id": ["widget"]}, {"document_id": "gone"}))
def test_m5_a_broken_entry_never_breaks_the_page(contract, tmp_path, bad):
    write(tmp_path, [i | bad if i["key"] == "bond" else i for i in contract])
    got = shown()
    assert got["price_usd"] == 10_000_000 and (bad == {"clause": None} or "bond" not in [h["id"] for h in got["held"]])


def test_m5_broken_steps_start_and_files(contract, tmp_path):
    for value in ({"percent": 0.2}, {"from_week": 0, "to_week": 4, "percent": 0.1}, 1, None, {"from_week": 5, "to_week": None, "percent": None}):
        write(tmp_path, [*contract[:-1], contract[-1] | {"value": value}])
        assert shown()["late"] is None and shown()["unproven"] == 1
    write(tmp_path, [i | {"value": 1} if i["key"] == "start" else i for i in contract])
    assert shown()["start"] is None and shown()["days"] == []
    for whole in ([], {"items": {}}, {"items": [1, None]}, 5):
        (tmp_path / money_terms.FILE).write_text(json.dumps(whole), encoding="utf-8")
        assert shown() is None


def test_m3_two_answers_in_two_papers_prove_neither_whoever_looks(contract, tmp_path):
    _doc("other", "Widget letter.pdf", WORDS["price"][0].replace("10,000,000", "9,000,000"))
    write(tmp_path, [*contract, item("price", document_id="other", quote=WORDS["price"][0].replace("10,000,000", "9,000,000"), value=9_000_000)])
    assert shown() is None and shown(ALL | {"other"}) is None


def test_m2_a_paper_said_to_be_replaced_is_no_proof(contract):
    with db.connect() as conn:
        conn.execute("UPDATE document_classification SET superseded_by='x' WHERE document_id='widget'")
    assert shown() is None


def test_m3_only_for_who_may_open_the_papers(contract):
    assert shown(frozenset()) is None and money_terms.missing(AccessScope(user_id="u1", allowed_document_ids=ALL)) == []


def test_m3_what_the_library_lacks(contract):
    admin = AccessScope(user_id=None, allowed_document_ids=ALL, unrestricted=True)
    assert money_terms.missing(admin) == list(money_terms.NEEDED)
    _doc("co", "Widget_Change-Order_Log.xlsx", "x")
    _doc("form", "Exhibit C - Form of Performance Bond.pdf", "x")  # a blank form is no bond
    _doc("un", "Agreement not signed.pdf", "x")
    _doc("glue", "Bonding of pipe insulation.pdf", "x")
    assert money_terms.missing(admin) == [n for n in money_terms.NEEDED if n != "a list of Change Orders"]


def test_m4_the_reading_stands_beside_the_days(contract, monkeypatch, client):  # noqa: F811
    says(monkeypatch)
    body = client.get("/api/money").json()
    assert body["terms"]["price_usd"] == 10_000_000 and body["reading"]["state"] == "none" and body["missing"]
    client.post("/api/money")
    money_terms.READING.running.join(20)
    got = client.get("/api/money").json()["reading"]
    assert got["state"] == "ready" and got["headline"] == SAID["headline"] and client.get("/api/assistant/today").json()["state"] == "none"
    with db.connect() as conn:
        notices = json.loads(conn.execute("SELECT payload FROM messages WHERE role='assistant'").fetchone()["payload"])["notices"]
    papers = [p["document_id"] for c in got["cards"] for p in c["papers"]]
    assert "The contract person checks it" in got["note"] and "An engineer" not in got["note"]
    assert money_terms.READING.label in notices and chat_analyst.LABEL not in notices
    assert papers and set(papers) == {"spec"}  # the page on which its words were found
    with db.connect() as conn:
        assert "widget" in json.loads(conn.execute("SELECT payload FROM messages WHERE role='assistant'").fetchone()["payload"])["context_document_ids"]
        assert conn.execute("SELECT text FROM messages WHERE role='user'").fetchone()["text"].startswith(money_terms.READING.question)


def test_m4_the_proven_days_go_with_the_question(contract, monkeypatch):
    from app import technical_query_inbox

    monkeypatch.setattr(technical_query_inbox, "today", lambda: TODAY)
    said, papers = money_terms.known(AccessScope(user_id="u1", allowed_document_ids=ALL))
    assert papers == ALL
    assert "2025-12-02: last day for the contractor to report conflicts" in said and "21 days for the contractor's written notice" in said
    assert money_terms.known(AccessScope(user_id="u1", allowed_document_ids=frozenset())) == (assistant_today.CARD_FORM, frozenset())
    monkeypatch.setattr(chat_analyst, "hand_over", lambda ids: frozenset())  # the send gate holds the contract back
    assert money_terms.known(AccessScope(user_id="u1", allowed_document_ids=ALL)) == (assistant_today.CARD_FORM, frozenset())  # what to look for needs no contract


def test_m4_not_for_who_sees_a_part(monkeypatch, client, fresh):  # noqa: F811
    monkeypatch.setattr(assistant_today, "allowed", lambda scope: False)
    assert client.post("/api/money").status_code == 403 and client.get("/api/money").json()["reading"]["allowed"] is False
