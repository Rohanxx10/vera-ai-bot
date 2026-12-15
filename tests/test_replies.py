import json

import httpx

from conftest import tick
from vera.api import STATE
from vera.llm import LLMClient

AUTO = "Thank you for contacting us! Our team will respond shortly."


def reply(client, conv, msg, role="merchant", merchant="m_001", customer=None, turn=2):
    r = client.post("/v1/reply", json={"conversation_id": conv, "merchant_id": merchant, "customer_id": customer,
                                       "from_role": role, "message": msg, "received_at": "2026-04-26T11:00:00Z",
                                       "turn_number": turn})
    assert r.status_code == 200
    out = r.json()
    assert out["action"] in ("send", "wait", "end") and out.get("rationale")
    if out["action"] == "send":
        assert out["body"].strip() and out["cta"]
    if out["action"] == "wait":
        assert isinstance(out["wait_seconds"], int)
    return out


def start(client, tid="t_digest"):
    return tick(client, [tid])[0]["conversation_id"]


def test_four_identical_auto_replies_same_conversation(client):
    conv = start(client)
    outs = [reply(client, conv, AUTO, turn=i + 2) for i in range(4)]
    assert outs[0]["action"] == "send" and "automated" in outs[0]["body"].lower()
    assert outs[1]["action"] == "end"                      # one retry, then end
    assert outs[2]["action"] == "end" and outs[3]["action"] == "end"


def test_auto_reply_across_new_conversation_ids(client):
    # the supplied simulator uses a new conversation_id per turn
    a = reply(client, "conv_auto_1", AUTO)
    b = reply(client, "conv_auto_2", AUTO)
    assert a["action"] == "send" and b["action"] == "end"


def test_real_reply_resets_auto_streak(client):
    reply(client, "c1", AUTO)
    reply(client, "c1", "Yes go ahead")
    assert reply(client, "c2", AUTO)["action"] == "send"


def test_intent_acts_now_without_new_question(client):
    conv = start(client)
    out = reply(client, conv, "Ok lets do it. Whats next?")
    low = out["body"].lower()
    assert out["action"] == "send" and any(w in low for w in ("draft", "next", "confirm", "here"))
    assert not any(q in low for q in ("would you", "do you", "can you tell", "what if", "how about")) and "?" not in low
    assert reply(client, start(client, "t_perf"), "Yes please go ahead and send it")["action"] == "send"


def test_intent_on_unknown_conversation(client):
    assert reply(client, "never_seen", "yes")["action"] == "send"


def test_opt_out_apology_then_silence_and_no_future_sends(client):
    conv = start(client)
    out = reply(client, conv, "Stop messaging me. This is useless spam!")
    assert out["action"] == "send" and ("sorry" in out["body"].lower() or "apolog" in out["body"].lower())
    assert reply(client, conv, "hello?")["action"] == "end"
    assert tick(client, ["t_perf"]) == []                  # merchant suppressed for new triggers
    assert any("opted_out" in s for s in STATE.skip_log)


def test_not_interested_ends(client):
    assert reply(client, start(client), "Not interested, thanks")["action"] == "end"


def test_asks_for_time_waits(client):
    out = reply(client, start(client), "I'm busy right now, call me later")
    assert out["action"] == "wait" and out["wait_seconds"] >= 60
    assert reply(client, start(client, "t_perf"), "kal baat karte hain")["wait_seconds"] == 86400


def test_off_topic_polite_line_back_to_mission(client):
    out = reply(client, start(client), "Can you help me with my GST filing?")
    low = out["body"].lower()
    assert out["action"] == "send" and "ca" in low and "go ahead" in low


def test_hindi_message_gets_hinglish_reply(client):
    out = reply(client, start(client), "Mujhe join karna hai, kya karna hoga?")
    assert out["action"] == "send"
    from vera.ctx import hindi_marker_count
    out = reply(client, start(client, "t_perf"), "haan kar do")
    assert out["action"] == "send" and hindi_marker_count(out["body"]) >= 1
    out = reply(client, "cx", "mat bhejo message, pareshan mat karo")
    assert out["action"] == "send" and "sorry" in out["body"].lower()


def test_customer_slot_choice(client):
    conv = start(client, "t_recall")
    out = reply(client, conv, "2", role="customer", customer="c_001")
    assert out["action"] == "send" and "Thu 6 Nov, 5pm" in out["body"]


def test_open_question_fallback_has_no_invented_facts(client):
    out = reply(client, start(client), "How many patients were in the study and what does it cost?")
    assert out["action"] == "send" and "check" in out["body"].lower()


def test_open_question_uses_llm_when_valid(client):
    def h(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(
            {"body": "It covered 2,100 patients per the digest. Want me to draft the patient note?"})}}]})
    STATE.llm = LLMClient("k", "m", "http://g.test/v1", 1.0, transport=httpx.MockTransport(h))
    conv = start(client)
    out = reply(client, conv, "How many patients were in the study?")
    assert "2,100" in out["body"]


def test_open_question_llm_invents_number_rejected(client):
    def h(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(
            {"body": "It covered 9,999 patients. Want a draft?"})}}]})
    STATE.llm = LLMClient("k", "m", "http://g.test/v1", 1.0, transport=httpx.MockTransport(h))
    out = reply(client, start(client), "How many patients?")
    assert "9,999" not in out["body"]


def test_reply_never_crashes_on_garbage(client):
    r = client.post("/v1/reply", content=b"{{{", headers={"content-type": "application/json"})
    assert r.status_code == 200 and r.json()["action"] in ("send", "wait", "end")
    r = client.post("/v1/reply", json={"message": 123})
    assert r.status_code == 200 and r.json()["action"] in ("send", "wait", "end")


def test_no_repeat_of_same_bot_message(client):
    conv = start(client)
    reply(client, conv, "yes go ahead")
    out = reply(client, conv, "yes go ahead")             # identical bot text would be a repeat
    assert out["action"] == "wait"


def test_turn_cap_ends_conversation(client):
    conv = start(client)
    actions = [reply(client, conv, f"What about option number {i}, tell me more about it please?")["action"]
               for i in range(12)]
    assert "end" in actions
