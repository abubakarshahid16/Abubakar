"""Goal 2 (16 Dec 2026): a quote is confirmed only where the page does not deny what the quote states. Invented text only."""
import time

from app.model_evidence import claim_quote_verified as ok

PAGE = "Clause 7.2: Welding of the support frame is not permitted for carbon steel parts. Painting is permitted on site."


def test_quote_after_not_is_refused():
    assert not ok("permitted for carbon steel parts", PAGE)


def test_quote_with_its_own_not_is_confirmed():
    assert ok("is not permitted for carbon steel parts", PAGE)


def test_ellipsis_skipping_not_is_refused():
    assert not ok("Welding of the support frame is ... permitted for carbon steel", PAGE)


def test_ellipsis_not_skipping_a_denial_is_confirmed():
    assert ok("Clause 7.2: Welding ... support frame is not permitted", PAGE)


def test_same_words_elsewhere_without_denial_confirm():
    page = "Item A: hot work is not allowed in zone 1 areas. Item B: hot work is allowed in zone 1 areas after a permit."
    assert ok("allowed in zone 1 areas", page)


def test_other_denials():
    cases = [("Field joints shall never be coated before test pressure is held.", "be coated before test pressure", "never be coated before test"),
             ("The vendor cannot be released from the hold point without inspection.", "be released from the hold point", "cannot be released from the hold"),
             ("Use a non-return valve on each pump discharge line.", "return valve on each pump", "non-return valve on each pump"),
             ("No welding is permitted on the pressure boundary after stress relief.", "welding is permitted on the pressure", "No welding is permitted on the")]
    for page, without, with_denial in cases:
        assert not ok(without, page), page
        assert ok(with_denial, page), page  # the same place IS confirmed when the quote keeps the denial


def test_number_label_no_is_not_a_denial():
    assert ok("3 pump shall have a mechanical seal", "Pump No 3 pump shall have a mechanical seal fitted.")
    assert ok("5 shall be stainless steel", "Item No. 5 shall be stainless steel throughout.")


def test_plain_quote_unchanged():
    assert ok("Painting is permitted on site", PAGE)
    assert not ok("Painting is forbidden on site", PAGE)


def test_speed_repeated_phrase_and_spaces():
    page = ("is permitted here. " * 20000) + " x"
    t = min((lambda s: (ok("is permitted here ... missing words", page), time.perf_counter() - s)[1])(time.perf_counter())
            for _ in range(3))
    assert t < 0.5
    t = min((lambda s: (ok("abc def ghi", " " * 50000 + "x"), time.perf_counter() - s)[1])(time.perf_counter()) for _ in range(3))
    assert t < 0.5


def test_no_cell_on_the_row_above_is_not_a_denial():
    """A plain-text sheet: a bare "No" ends one row; the next row's quote must still be confirmed (review A, #2274)."""
    page = "Insulation No\nDesign pressure 16 barg at 120 C\nHeat tracing No\nCorrosion allowance 3 mm on shell\n"
    assert ok("Design pressure 16 barg at 120 C", page)
    assert ok("Corrosion allowance 3 mm on shell", page)
    # the same words after "No" on ONE line stay refused
    assert not ok("welding is permitted on the shell", "No welding is permitted on the shell after test.")


def test_speed_denied_skip_with_repeated_pieces():
    page = ("alpha beta gamma. " * 60) + ("filler words here. " * 5000) + ("not delta epsilon zeta. " * 60)
    t = min((lambda s: (ok("alpha beta gamma ... delta epsilon zeta", page), time.perf_counter() - s)[1])(time.perf_counter())
            for _ in range(3))
    assert t < 0.5


def test_wrapped_sentence_keeps_the_denial_of_the_line_above():
    """Prose wrapped mid-sentence: the denial ends the line above and the quote goes on in lower case (review A, #2274)."""
    for page in ("Stress relief shall not\nbe carried out after the final hydrotest.",
                 "Field joints shall never\nbe coated before test pressure is held.",
                 "The vendor cannot\nbe released from the hold point without inspection.",
                 "Final coating shall not\r\nbe applied before the holiday test."):
        quote = page.split("\n", 1)[1].strip().rstrip(".")
        assert not ok(quote, page), page
