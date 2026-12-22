"""A TQ / CFC reply is as short as COMPANY signs it, one answer for all the items it settles, and follows COMPANY's earlier replies
(owner, 22 Dec 2026: the first Claude replies ran to 1,400 words where COMPANY signed one sentence). Invented values."""

from app import answer as A
from app import technical_query_agent as G
from app import technical_query_auto as Q
from app import technical_query_reply_format as F
from app import technical_query_rulings as RU


def said(text: str) -> str:
    return " ".join(text.split())


def test_the_reply_is_asked_for_short_and_one_answer_covers_its_items():
    lead = said(A._QUERY_REPLY_LEAD)
    assert "one to five sentences" in lead and "give it ONCE for all of them" in lead and "THE ROUTE COMES FIRST" in lead
    assert lead.index("read them first") < lead.index("take the same position and the same route")
    assert "one to five sentences" in F.INSTRUCTION and "one paragraph for all the items" in F.INSTRUCTION.lower()
    assert "at most two supporting sentences" in F.WRITING


def test_a_paragraph_that_names_its_items_counts_as_their_answer():
    question = "Please provide:\n1. the invented isometrics\n2. the invented model\n3. the invented loads"
    reply = "**Company evaluation**\nItems 1 to 3 \u2013 through interface. COMPANY answers this once [S1]."
    assert Q.answered_items(reply) == {1, 2, 3}
    assert Q.unanswered_mark(reply, question) is None


def test_the_look_through_searches_the_route_and_more_earlier_replies():
    assert "HOW the project handles this kind of request" in G.SYSTEM
    assert RU.MAX_RELATED_REPLIES >= 8
