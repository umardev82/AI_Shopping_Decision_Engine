"""The OpenAI adapter, through the real SDK with a fake network."""
import json

import httpx
import pytest

from app.services.explain import Lines
from app.services.extraction.parser import LLMFacts
from app.services.intent import LLMIntent
from app.services.llm import LLMError, OpenAILLM, Usage

GOOD = {"lines": [{"offer_id": "1", "sentence": "Cheapest in the list."}]}


def reply(content, status="completed"):
    return httpx.Response(200, json={
        "id": "r", "object": "response", "created_at": 1, "model": "m", "status": status, "parallel_tool_calls": True, "tool_choice": "auto", "tools": [],
        "output": [{"type": "message", "id": "m", "role": "assistant", "status": status, "content": [content]}],
        "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15, "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}})


def text(s, **k):
    return reply({"type": "output_text", "text": s, "annotations": []}, **k)


def llm(answers, sent, model="gpt-6.2-sol"):
    def h(r):
        sent.append(json.loads(r.content))
        return answers.pop(0) if len(answers) > 1 else answers[0]
    return OpenAILLM("k", 5, dict.fromkeys(("intent", "extract", "explain"), model), httpx.AsyncClient(transport=httpx.MockTransport(h)))


async def test_answer_is_parsed_and_counted():
    sent, u = [], Usage()
    out = await llm([text(json.dumps(GOOD))], sent).structured("explain", "hi", Lines, u)
    assert out.lines[0].offer_id == "1" and (u.calls, u.input_tokens, u.output_tokens) == (1, 10, 5)
    b = sent[0]
    assert b["store"] is False and b["reasoning"] == {"effort": "low"} and b["text"]["format"]["strict"] and b["input"] == "hi"
    sent = []
    await llm([text(json.dumps(GOOD))], sent, "gpt-4.1").structured("explain", "hi", Lines, u)
    assert "reasoning" not in sent[0]


async def test_bad_json_is_tried_again_and_refusal_is_not():
    sent = []
    assert await llm([text("{"), text(json.dumps(GOOD))], sent).structured("explain", "x", Lines, Usage())
    assert len(sent) == 2
    sent = []
    with pytest.raises(LLMError):
        await llm([reply({"type": "refusal", "refusal": "no"})], sent).structured("explain", "x", Lines, Usage())
    assert len(sent) == 1


@pytest.mark.parametrize(("code", "err", "want"), [(429, "insufficient_quota", "no credit"), (401, "invalid_api_key", "status 401"), (404, "model_not_found", "status 404")])
async def test_errors_let_the_caller_fall_back(code, err, want):
    bad = httpx.Response(code, headers={"x-should-retry": "false"}, json={"error": {"message": "m", "code": err, "type": err}})
    with pytest.raises(LLMError, match=want):
        await llm([bad], []).structured("explain", "x", Lines, Usage())


@pytest.mark.parametrize("schema", [LLMIntent, LLMFacts, Lines])
def test_schemas_follow_openai_strict_rules(schema):
    from openai.lib._pydantic import to_strict_json_schema

    def walk(n):
        if isinstance(n, dict):
            assert not {"default", "allOf", "not", "if", "oneOf"} & (n.keys() - (n.get("properties") or {}).keys())
            if "properties" in n:
                assert n["additionalProperties"] is False and set(n["required"]) == set(n["properties"])
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)
    walk(to_strict_json_schema(schema))


def test_request_numbers_only_as_not_confirmed():
    from app.services.explain import supported
    facts, q = '{"price": "PKR 3000.00", "why_not": ["Size list not found on the page"]}', "shoes size 42"
    assert supported("At PKR 3,000 it is cheap, but the page doesn’t confirm size 42.", facts, q)
    assert supported("The page does not confirm size 42.", facts, q)
    assert not supported("At PKR 3,000 it is available in size 42.", facts, q)
    assert not supported("It costs PKR 2,000 and does not confirm size 42.", facts, q)
    assert not supported("The page does not confirm size 42.", facts)
