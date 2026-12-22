"""How a claim is stored: two claims are one only when they are the same sentence, and the quote kept is the quote that
was checked."""
from groundswell import claims
from groundswell.types import Page


def read(state, pairs, url="https://news.example/a"):
    """One page whose text is the quotes, read with the given (claim, quote) pairs as the model's reply."""
    page = Page(url=url, success=True, title="News", content=" ".join(q for _, q in pairs))
    reply = {"claims": [{"claim": c, "quote": q, "subject": "", "date": "", "attribution": "", "status": "reported",
                         "originator": ""} for c, q in pairs]}
    return claims.merge(state, claims.extract_page(reply, url, page.title, 0, page.content, page), 0.0)


def test_claims_that_differ_in_a_word_are_two_claims():
    for a, b in (("The court issued an arrest warrant for John Smith.", "The court overturned an arrest warrant for John Smith."),
                 ("Acme did pay the fine.", "Acme did not pay the fine."),
                 ("John Smith resigned as chief executive.", "John Smith resigned as chief executive in November 2026."),
                 ("John Smith has resigned.", "The board announced that John Smith has resigned.")):
        state = claims.LedgerState()
        assert read(state, [(a, a), (b, b)]) == 2
        assert [c.claim for c in state.ledger] == [a, b]


def test_the_same_sentence_is_stored_once_and_counted():
    state = claims.LedgerState()
    said = "The court overturned the arrest warrant for John Smith."
    assert read(state, [(said, said)]) == 1
    assert read(state, [(said.upper().rstrip("."), said)], url="https://other.example/b") == 0
    assert len(state.ledger) == 1 and state.ledger[0].repeats == 2


def test_the_quote_stored_is_the_whole_quote_that_was_checked():
    quote = ("The regulator said that the bank had failed for years to check where the money of its clients came from, "
             "that the board had been told so in writing more than once by its own auditors and by the supervisors of "
             "two other countries, that nothing had been done about it until the newspapers wrote of the matter, and "
             "that for each of these failures, taken alone, it would have to pay; the penalty it set in the end, after "
             "hearing the bank, was 100,000 euros for every day until the order is carried out in full by Northbank.")
    assert len(quote) > 400
    state = claims.LedgerState()
    read(state, [("The regulator set a penalty of 100,000 euros for every day for Northbank.", quote)])
    assert [c.quote for c in state.ledger] == [quote]
