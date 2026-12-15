import json

import httpx

from conftest import tick
from vera.api import STATE
from vera.llm import LLMClient

GOOD_PERF = ("Dr. Meera, aapke calls 7d mein 50% down hain (baseline 12). "
             "Kahein toh main dekh lun ki kya badla?")


def llm_with(handler, timeout=1.0):
    calls = []

    def wrap(request):
        body = json.loads(request.content)
        calls.append(body)
        return handler(request, body, len(calls))
    return LLMClient("test-key", "test-model", "http://groq.test/openai/v1", timeout,
                     transport=httpx.MockTransport(wrap)), calls


def ok(text):
    return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"body": text})}}]})


def test_valid_llm_message_used_and_request_shape(client):
    STATE.llm, calls = llm_with(lambda r, b, n: ok(GOOD_PERF))
    acts = tick(client, ["t_perf"])
    assert acts[0]["body"] == GOOD_PERF
    assert len(calls) == 1 and calls[0]["temperature"] == 0 and calls[0]["model"] == "test-model"
    user = json.loads(calls[0]["messages"][1]["content"])
    assert user["FACTS"]["delta"] == "50%" and user["AUDIENCE"] == "merchant"


def test_bad_then_good_retries_once_with_feedback(client):
    def h(r, b, n):
        return ok(GOOD_PERF.replace("50%", "73%")) if n == 1 else ok(GOOD_PERF)
    STATE.llm, calls = llm_with(h)
    acts = tick(client, ["t_perf"])
    assert acts[0]["body"] == GOOD_PERF and len(calls) == 2
    assert "PREVIOUS_ATTEMPT_REJECTED_FOR" in json.loads(calls[1]["messages"][1]["content"])


def test_always_bad_falls_back_to_template(client):
    STATE.llm, calls = llm_with(lambda r, b, n: ok("Dr. Meera, a miracle fix, guaranteed 99% more calls!"))
    acts = tick(client, ["t_perf"])
    assert len(calls) == 2 and "miracle" not in acts[0]["body"] and "50%" in acts[0]["body"]


def test_llm_http_error_falls_back(client):
    STATE.llm, calls = llm_with(lambda r, b, n: httpx.Response(500, text="boom"))
    acts = tick(client, ["t_perf"])
    assert len(acts) == 1 and "50%" in acts[0]["body"]


def test_llm_garbage_json_falls_back(client):
    STATE.llm, _ = llm_with(lambda r, b, n: httpx.Response(200, json={"choices": [{"message": {"content": "not json"}}]}))
    assert len(tick(client, ["t_perf"])) == 1


def test_cache_gives_identical_output_and_single_call(client):
    STATE.llm, calls = llm_with(lambda r, b, n: ok(GOOD_PERF))
    a = tick(client, ["t_perf"])[0]["body"]
    STATE.used_keys.clear(); STATE.conversations.clear(); STATE.sent_bodies.clear()
    b = tick(client, ["t_perf"])[0]["body"]
    assert a == b and len(calls) == 1


def test_cta_is_deterministic_not_from_llm(client):
    STATE.llm, _ = llm_with(lambda r, b, n: ok(GOOD_PERF))
    assert tick(client, ["t_perf"])[0]["cta"] == "binary_yes_no"


def test_documented_compose_contract_offline():
    import bot
    from conftest import CATEGORY, CUSTOMER, MERCHANT, TRIGGERS
    out = bot.compose(CATEGORY, MERCHANT, TRIGGERS["t_perf"])
    assert set(out) == {"body", "cta", "send_as", "suppression_key", "rationale"}
    out2 = bot.compose(CATEGORY, MERCHANT, TRIGGERS["t_placeholder"])       # no detail -> merchant facts
    assert "2.1%" in out2["body"] and "no detail" in out2["rationale"]
    out3 = bot.compose(CATEGORY, MERCHANT, TRIGGERS["t_recall"], CUSTOMER)
    assert out3["send_as"] == "merchant_on_behalf" and "Priya" in out3["body"]
    assert bot.compose(CATEGORY, MERCHANT, TRIGGERS["t_perf"]) == out        # deterministic


def test_placeholder_never_reuses_kind_specific_wording():
    import bot
    from conftest import CATEGORY, MERCHANT, trig
    t = trig("tp", "perf_dip", payload={"placeholder": True, "metric_or_topic": "perf_dip"})
    out = bot.compose(CATEGORY, MERCHANT, t)
    low = out["body"].lower()
    assert "what changed" not in low and "dip" not in low and "down" not in low
    assert "2.1%" in out["body"] and "3%" in out["body"]
