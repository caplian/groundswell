"""Gathering rules: the hand changes to the generated module."""
from types import SimpleNamespace

from investigator import gather_rules as g


def test_thread_names_hyphenated_title_does_not_crash():
    """A title word glued to the next ("CEO's") is one token that splits into two words."""
    c = SimpleNamespace(claim="Jane Roe is serving as interim leadership for Acme following the CEO's departure.",
                        subject="Acme", quote="", attribution="", originator="", url="https://x.example/", subq=1)
    out = g._thread_names(c.claim, [], lambda n: False, "", [c], [], [])
    assert "Jane Roe" in out


def test_countries_are_not_thread_names():
    c = SimpleNamespace(claim="Acme moved its holding to the British Virgin Islands and sold assets in Russia.",
                        subject="Acme", quote="", attribution="", originator="", url="https://x.example/", subq=1)
    out = g._thread_names(c.claim, ["Acme"], lambda n: False, "", [c], [], [])
    assert "Russia" not in out and "British Virgin Islands" not in out


def test_outlets_are_known():
    assert g._is_outlet("Reuters") and g._is_outlet("The Wall Street Journal") and not g._is_outlet("Acme Ltd")
