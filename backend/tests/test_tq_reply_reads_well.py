"""A reply reads as a letter: proof stays beside it, and naming a document is not a figure to be checked (22 Dec 2026). Invented text."""
import json

import pytest

from app import answer as A
from app import technical_query_letter as L

PASSAGES = [
    {"text": "The Contractor shall provide a double seal at every invented purge point and update the drawing ZZ-DRW-9021."},
    {"text": "9001 Invented attachment Note QN- 0903. The seal is given to avoid mixing and to follow the invented plan. The gap is 40 mm."},
]
SAID = "the seal is allowed only after a witnessed test"


def letter(answer: str) -> dict:
    """The letter of a reply as it is stored: through the quote check first, then split."""
    stored, *_ = A.verify_claims(answer, [{"text": f"In general {SAID}. A second reading by the maker is needed."}], dropped=[], label_failed=True)
    return L.split({"answer": stored, "citations_json": json.dumps([{"label": "S1", "exact_quote": SAID}])}, [])


def test_a_heading_and_the_source_list_do_not_repeat_the_words_a_sentence_prints():
    out = letter(f'**Company evaluation**\nPurge seal \u2013 not accepted [S1 "{SAID}"]. COMPANY does not take the invented part [S1 "{SAID}"].\n\n'
                 f'**Basis**\n- Invented schedule, clause on parts [S1 "{SAID}"].\n- Invented plan [S1 "A second reading by the maker is needed"].')  # fmt: skip
    assert out["text"].count(SAID) == 1 and f"the invented part \u201c{SAID}\u201d" in out["text"]
    assert "A second reading by the maker is needed" in out["text"]  # printed nowhere else: stays
    assert "Purge seal \u2013 not accepted." in out["text"]


@pytest.mark.parametrize("raw", [True, False])
@pytest.mark.parametrize("body", [
    'The seal is allowed after a test [S1 "{q}"].',  # the sentence says most of the words, so it does not print the quote
    'Numbers compared: 40 mm (invented) against 50 mm (needed); difference 10 mm [S1 "{q}"].',  # goes to the panel, not the letter
    "COMPANY has read the request.",
])  # fmt: skip
def test_a_condition_never_leaves_the_whole_letter(body, raw):
    answer = (f'**Company evaluation**\nPurge seal \u2013 clarified [S1 "{SAID}"]. {body.format(q=SAID)}\n\n'
              f'**Basis**\n- Invented schedule [S1 "{SAID}"].')  # fmt: skip
    out = L.split({"answer": answer, "citations_json": json.dumps([{"label": "S1", "exact_quote": SAID}])}, []) if raw else letter(answer)
    assert "only after a witnessed test" in out["text"]


def test_an_item_never_loses_its_condition_to_another_item():
    out = letter(f'**Company evaluation**\nPurge seal \u2013 accepted [S1 "{SAID}"]. COMPANY has no further comment.\n\n'
                 f'Vent part \u2013 not accepted [S1 "{SAID}"]. COMPANY does not take the invented part [S1 "{SAID}"].')  # fmt: skip
    first = out["text"].split("Vent part")[0]
    assert "only after a witnessed test" in first and out["text"].count(SAID) == 2


def test_a_section_after_the_source_list_is_text_again():
    out = letter(f'COMPANY does not take the invented part [S1 "{SAID}"].\n\n**Basis**\n- Invented schedule [S1 "{SAID}"].\n\n'
                 f'**Next steps**\nThe maker of the part agrees to this rule [S1 "{SAID}"].')  # fmt: skip
    assert out["text"].count(SAID) == 2


def test_a_source_line_that_leans_on_its_quote_keeps_it():
    out = letter(f'COMPANY does not take the invented part [S1 "{SAID}"].\n\n**Basis**\n- The invented schedule states [S1 "{SAID}"].')
    assert out["text"].count(SAID) == 2


def held(text: str, passages=PASSAGES) -> bool:
    out, *_ = A.verify_claims(text, passages, dropped=[], label_failed=True)
    return "to be checked" in out


SEAL = '[S1 "shall provide a double seal at every invented purge point"]'
MIX = '[S2 "The seal is given to avoid mixing"]'


@pytest.mark.parametrize("text", [
    f"The contractor updates drawing ZZ-DRW-9021 {SEAL}.",
    f"Clarification 9001 gives the reason for the seal {MIX}.",
    f"Design Note QN-0903 asks for a double seal at every purge point {SEAL} {MIX}.",  # the source that prints the name is cited too
])  # fmt: skip
def test_a_name_the_cited_page_prints_is_not_a_figure_to_check(text):
    assert not held(text)


@pytest.mark.parametrize("text", [
    f"Design Note QN-0999 asks for a double seal at every purge point {SEAL}.",  # printed nowhere
    f"Design Note QN-0903 asks for a double seal at every purge point {SEAL}.",  # printed only on a page not cited
    f"Clarification 9002 gives the reason for the seal {MIX}.",
    f"Clarification 9001 gives the reason for the seal {SEAL}.",
    f"Design Note QN-0903 asks for a seal gap of 55 mm {MIX}.",  # a real figure stays checked
    f"The gap in Table QN-0903 55 mm applies {MIX}.",  # nor does the figure after a name become a table's number
])  # fmt: skip
def test_an_unprinted_name_or_a_wrong_figure_is_still_held(text):
    assert held(text)


@pytest.mark.parametrize("claim, here, elsewhere", [
    ("Pump P-0102 has a raised face flange", "P-0101", "P-0102"),
    ("The rating is CL-0150", "CL-0300", "CL-0150"),
    ("The bolts follow specification A193-B7", "bolts A193-B8M", "A193-B7"),
    ("Datasheet P-0102 has a raised face flange", "Datasheet for pump P-101A", "P-0102"),
    ("Design Note QN-0903 asks for the flange", "Design Note MEC-17", "See Design Note QN-0903"),
    ("The required response 60 seconds applies", "60 minutes", "none"),
    ("The response 40 % applies", "40 bar", "none"),
    ("Clarification 30 covers the flange", "Page 30 of 90", "none"),
    ("Response 7 covers the flange", "See clause 7 Flanges", "none"),
    ("Clarification 55 covers the flange", "gap 0.55 mm", "none"),
    ("The line size is 5-CL150", "2.5-CL150", "none"),
])  # fmt: skip
def test_a_name_the_cited_page_does_not_print_is_never_verified_from_another_page(claim, here, elsewhere):
    passages = [{"text": f"The invented flange shall be raised face with a spiral gasket. {here}."}, {"text": f"Other page: {elsewhere}."}]
    if A.ground_numbers(f"{claim} [S1].", passages)[1]:  # what the figure check held before this step is held still
        assert held(f'{claim} [S1 "shall be raised face with a spiral gasket"].', passages)


def test_long_text_is_read_fast():
    import time

    start = time.monotonic()
    A._without_printed_names("Design Note QN-0903 applies.", [{"text": " " * 100_000 + "x"}, {"text": " -" * 50_000}])
    A._without_printed_names("A-" * 50_000 + " response " * 10_000, PASSAGES)
    L._not_said_twice([[{"t": "\u201cinvented " * 20_000, "n": None}], [{"t": "a \u201cb\u201d " * 20_000, "n": None, "head": True}]])
    assert time.monotonic() - start < 3


def test_the_document_list_is_read_once_for_all_the_sources_of_a_query(monkeypatch):
    from app import technical_query_contracts as C
    from app.aim_review import library

    reads = []
    rows = [{"id": "d1", "document_role": "COMPANY_STANDARD", "title": "Invented one"}, {"id": "d2", "document_role": C.ROLE, "title": "Two"}]
    monkeypatch.setattr(library, "library", lambda conn, within=None, **_k: reads.append(1) or [r for r in rows if r["id"] in within])
    one = {d: C.source_of(None, d) for d in ("d1", "d2", "d3")}
    reads.clear()
    assert C.sources_of(None, ["d1", "d2", "d3", "d1"]) == one and len(reads) == 1


def test_chat_is_unchanged():
    out, _v, _c, removed = A.verify_claims(f"Design Note QN-0903 asks for a double seal {SEAL}.", PASSAGES)
    assert removed == 1 and "0903" not in out


def test_the_reply_rules_say_conflict_first_and_aim_short():
    from app.technical_query_reply_format import INSTRUCTION

    assert "IS THERE A CONFLICT" in A._QUERY_REPLY_LEAD and "AIM FOR" in INSTRUCTION


def test_the_reply_version_is_one_small_read_with_the_persons_own_view(monkeypatch):
    import sqlite3
    from contextlib import nullcontext

    from app import technical_queries as Q

    conn = sqlite3.connect(":memory:")
    conn.executescript("CREATE TABLE technical_queries(id, owner_user_id, assignee_user_id);"
                       "CREATE TABLE query_drafts(query_id, version);"
                       "INSERT INTO technical_queries VALUES ('q1','ann',NULL),('q2','ann','ben');"
                       "INSERT INTO query_drafts VALUES ('q2',1),('q2',3);")  # fmt: skip
    monkeypatch.setattr(Q, "connect", lambda: nullcontext(conn))
    assert Q.reply_version("q1", "ann", False, False) == 0
    assert Q.reply_version("q2", "ben", False, False) == 3
    assert Q.reply_version("q1", "ben", False, False) is None  # not theirs: the same as not found
    assert Q.reply_version("q1", None, False, False) is None
    assert Q.reply_version("q1", None, True, False) == 0


# ------------------------------------------------------------------ the shortening step (owner, 22 Dec 2026)

import json as _json  # noqa: E402

from app import technical_query_reply_format as _RF  # noqa: E402

_LONG = {
    "evaluation": ["Drain routing – no conflict. " + "The invented background goes on and on here. " * 30 + 'Clause 6.1 allows it [S1 "only in remote areas"].',
                   "Second option – not accepted. It does not meet clause 5.2 [S2]."],
    "resolution": ["Submit the revised layout."], "basis": ["Invented Standard Q [S1]"], "position": None, "information_required": [],
    "stances": [{"paragraph": 1, "stance": "information_only", "sources": [1], "covers": [1]},
                {"paragraph": 2, "stance": "not_accepted", "sources": [2], "covers": [2]}],
}  # fmt: skip


def _short(**more):
    return _json.dumps({**_LONG, "evaluation": ['There is no conflict: clause 6.1 decides it [S1 "only in remote areas"].',
                                                "The second option is not accepted under clause 5.2 [S2]."], **more})  # fmt: skip


def test_a_long_reply_is_sent_back_once_and_a_short_one_is_not():
    ask = _RF.shorten_prompt(_json.dumps(_LONG))
    assert ask and "SHORTEN THE REPLY ABOVE" in ask and "only in remote areas" in ask
    assert _RF.shorten_prompt(_short()) is None
    assert _RF.shorten_prompt("no object here") is None  # `assemble` says that


def test_the_shorter_reply_is_kept_only_when_it_brings_nothing_new_and_drops_no_refusal():
    first = _json.dumps(_LONG)
    assert _RF.shorter(first, _short()) == _short()
    refused = {
        "a new source": _short(resolution=["Submit it under the plan [S7]."]),
        "a new figure": _short(resolution=["Submit it in 14 days."]),
        "a new quote": _short(basis=['Invented Standard Q [S1 "in every area"]']),
        "a dropped refusal": _short(stances=[{"paragraph": 1, "stance": "confirmed", "sources": [1]}]),
        "longer": _json.dumps({**_LONG, "resolution": ["Submit the revised layout and one thing more."]}),
        "no reply object": "sorry",
    }
    for why, second in refused.items():
        assert _RF.shorter(first, second) == first, why


def _one(first_stance, first_text, second_stance, second_text, first=None, second=None, covers=(1,)):
    """A long first reply of one paragraph and its shorter form: is the shorter one used?"""
    long = {**_LONG, "evaluation": [first_text + " The invented background goes on. " * 30], **(first or {}),
            "stances": [{"paragraph": 1, "stance": first_stance, "sources": [1]}]}  # fmt: skip
    short = {**_LONG, "evaluation": [second_text], **(second or {}),
             "stances": [{"paragraph": 1, "stance": second_stance, "sources": [1], "covers": list(covers)}]}  # fmt: skip
    return _RF.why_not_shorter(_json.dumps(long), _json.dumps(short))


def test_shortening_never_loses_what_the_reply_decided():
    ok = "Confirmed [S1]."
    assert _one("confirmed", ok, "confirmed", ok) is None
    assert _one("confirmed_with_condition", "Confirmed if tested first [S1].", "confirmed", ok) == "stance"
    assert _one("confirmed_with_condition", "Confirmed if tested first [S1].", "confirmed_with_condition", ok) == "condition"
    assert _one("confirmed", "Confirmed unless buried [S1].", "confirmed", ok) == "condition"
    assert _one("not_accepted", "Not accepted [S1].", "confirmed", ok) == "stance"
    assert _one("confirmed", ok, "confirmed", ok, covers=()) == "stance"
    assert _one("confirmed", ok + " The cited clause was not found.", "confirmed", ok) == "not_found"
    assert _one("confirmed", ok + " There is no conflict.", "confirmed", ok) == "conflict"
    assert _one("confirmed", ok + " There is no conflict.", "confirmed", ok + " There is a conflict.") == "no_conflict"
    assert _one("confirmed", ok, "confirmed", ok, first={"next_step": "No cost or schedule impact."}) in {"cost", None}
    assert _one("confirmed", ok + " No schedule impact.", "confirmed", ok) == "cost"
    asks = {"information_required": ["The invented duty point"]}
    assert _one("not_yet_confirmed", "Not yet confirmed [S1].", "not_yet_confirmed", "Not yet confirmed [S1].", first=asks) == "information"


def test_two_decisions_are_never_merged_or_swapped():
    first = _json.dumps(_LONG)
    s = _LONG["stances"]
    swapped = [{**s[0], "covers": [2]}, {**s[1], "covers": [1]}]
    merged = [{"paragraph": 1, "stance": "not_accepted", "sources": [1], "covers": [1, 2]}]
    assert _RF.why_not_shorter(first, _short(stances=swapped)) == "stance"
    assert _RF.why_not_shorter(first, _short(stances=merged)) == "stance"


def test_a_quote_after_a_whole_sentence_stays_only_when_it_changes_what_the_sentence_says():
    from app.technical_query_letter import letter_words

    assert letter_words('The contractor develops the drain design [S1 "Responsibility for same is shown as Contractor"].')[0] == (
        "The contractor develops the drain design.")
    assert "only in remote areas" in letter_words('The clause allows a local vessel [S1 "allowed only in remote areas"].')[0]
    for says in ("cannot be used underground", "prohibited underground", "after written consent", "at the cost of the contractor"):
        assert says in letter_words(f'The clause allows a local vessel [S1 "{says}"].')[0]
    assert "a clear height" in letter_words('Clause 7.2 requires [S1 "a clear height of the pit"].')[0]


def test_the_app_is_asked_once_more_and_a_failed_shortening_keeps_the_first_reply(monkeypatch):
    from app import answer as A
    from app import chat_model, claude_host

    class Host(claude_host.HostProvider):
        def __init__(self):  # no queue: nothing is written
            pass

    host, asked = Host(), []
    monkeypatch.setattr(chat_model, "provider", lambda preference=None: host)

    def generate(system, prompt, **kw):
        asked.append(prompt)
        if len(asked) == 1:
            return {"response": _json.dumps(_LONG)}
        if fail:
            raise RuntimeError("the app went away")
        return {"response": _short()}

    monkeypatch.setattr(chat_model, "generate", generate)
    for fail, words in ((False, "The second option is not accepted"), (True, "The invented background")):
        asked.clear()
        with A.query_reply(None):
            out = A._call_model("QUESTION: invented", 5)["response"]
        assert len(asked) == 2 and "SHORTEN" in asked[1] and words in out
