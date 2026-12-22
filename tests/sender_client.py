"""The real model client (llm.LLMClient) driven by a test function in place of the server: `send(body)` returns the
reply text, or {"content", "finish_reason"}; the request goes through the client's own request and reply code."""
import json

import httpx

from investigator import llm


def client_for(send, store=None, model="m"):
    def answer(request):
        got = send(json.loads(request.content))
        got = got if isinstance(got, dict) else {"content": got}
        return httpx.Response(200, json={"choices": [{"message": {"content": got["content"]},
                                                      "finish_reason": got.get("finish_reason", "stop")}],
                                         "usage": {"prompt_tokens": 0}})
    return llm.LLMClient("http://model.test", model, store=store, context=65536, transport=httpx.MockTransport(answer))
