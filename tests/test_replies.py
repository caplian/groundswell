"""The JSON call helper on the model seam."""
from investigator import replies


class Echo:
    def __init__(self, text):
        self.text, self.calls = text, []

    def chat(self, kind, messages, schema=None, **fields):
        self.calls.append((kind, messages, schema, fields))
        return self.text


def test_object_answers():
    assert replies.json_call(Echo('{"a": 1}'), "k", "p") == {"a": 1}
    assert replies.json_call(Echo('["a"]'), "k", "p") == {}          # an object was asked for
    assert replies.json_call(Echo("no json"), "k", "p") is None


def test_array_answers_and_one_seam():
    m = Echo('Example: ["x"]\n["a", "b"]')
    assert replies.json_call(m, "queries", "prompt", array=True, timeout=90, max_tokens=512) == ["a", "b"]
    kind, messages, schema, fields = m.calls[0]
    assert kind == "queries" and messages == [{"role": "user", "content": "prompt"}] and schema is None
    assert fields == {"temperature": 0.2, "max_tokens": 512, "timeout": 90}


def test_default_timeout_and_thinking_stripped():
    m = Echo('<think>maybe ["no"]</think>\n{"a": 2}')
    assert replies.json_call(m, "k", "p") == {"a": 2}
    assert m.calls[0][3]["timeout"] == replies.QUERY_TIMEOUT == 90
    assert replies.json_call(Echo("<thinking time=\"1\">x</thinking>[\"q\"]"), "k", "p", array=True) == ["q"]
    assert replies.json_call(Echo("<think>never closed {\"a\": 1}"), "k", "p") is None
