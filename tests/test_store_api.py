from conftest import CATEGORY, push, tick
from vera.api import STATE


def test_context_versioning(client):
    assert push(client, "merchant", "mx", {"a": 1}, 1).status_code == 200
    r = push(client, "merchant", "mx", {"a": 2}, 1)           # same version
    assert r.status_code == 409 and r.json() == {"accepted": False, "reason": "stale_version", "current_version": 1}
    assert STATE.store.get("merchant", "mx") == {"a": 1}      # unchanged
    assert push(client, "merchant", "mx", {"a": 3}, 5).status_code == 200
    assert STATE.store.get("merchant", "mx") == {"a": 3}
    r = push(client, "merchant", "mx", {"a": 9}, 4)           # lower version
    assert r.status_code == 409 and r.json()["current_version"] == 5


def test_context_bad_input(client):
    r = client.post("/v1/context", json={"scope": "nope", "context_id": "a", "version": 1, "payload": {}})
    assert r.status_code == 400 and r.json()["reason"] == "invalid_scope"
    r = client.post("/v1/context", json={"scope": "merchant", "context_id": "a", "version": "1", "payload": {}})
    assert r.status_code == 400 and r.json()["accepted"] is False
    r = client.post("/v1/context", content=b"not json", headers={"content-type": "application/json"})
    assert r.status_code == 400


def test_healthz_and_metadata(client):
    h = client.get("/v1/healthz").json()
    assert h["status"] == "ok" and h["contexts_loaded"] == {"category": 1, "merchant": 2, "customer": 1, "trigger": 7}
    m = client.get("/v1/metadata").json()
    assert {"team_name", "team_members", "model", "approach", "contact_email", "version", "submitted_at"} <= set(m)


def test_tick_basic_shape_and_one_per_trigger(client):
    acts = tick(client, ["t_digest", "t_perf", "t_recall"])
    assert len(acts) == 3
    need = {"conversation_id", "merchant_id", "customer_id", "send_as", "trigger_id", "template_name",
            "template_params", "body", "cta", "suppression_key", "rationale"}
    for a in acts:
        assert need <= set(a) and a["body"].strip()
    assert len({a["conversation_id"] for a in acts}) == 3
    by = {a["trigger_id"]: a for a in acts}
    assert by["t_recall"]["send_as"] == "merchant_on_behalf" and by["t_recall"]["customer_id"] == "c_001"
    assert by["t_digest"]["send_as"] == "vera" and by["t_digest"]["customer_id"] is None


def test_tick_duplicate_suppression_and_expiry(client):
    assert len(tick(client, ["t_perf"])) == 1
    assert tick(client, ["t_perf"]) == []                      # suppression_key already used
    assert tick(client, ["t_expired"]) == []                   # expired vs tick now
    assert any("expired" in s for s in STATE.skip_log)
    assert len(tick(client, ["t_expired"], now="2026-03-01T00:00:00Z")) == 1   # not expired at that now


def test_tick_unknown_ids_empty_and_garbage(client):
    assert tick(client, ["does_not_exist"]) == []
    assert tick(client, []) == []
    r = client.post("/v1/tick", content=b"garbage", headers={"content-type": "application/json"})
    assert r.status_code == 200 and r.json() == {"actions": []}


def test_placeholder_trigger_not_sent_live(client):
    assert tick(client, ["t_placeholder"]) == []
    assert any("no_verifiable_anchor" in s for s in STATE.skip_log)


def test_unknown_kind_uses_generic_playbook(client):
    acts = tick(client, ["t_unknown"])
    assert len(acts) == 1 and "7" in acts[0]["body"] and "launch" in acts[0]["body"]


def test_both_trigger_shapes(client):
    acts = tick(client, ["t_inline"])                          # merchant_id inside payload, digest inline
    assert len(acts) == 1 and acts[0]["merchant_id"] == "m_001"
    assert "Lancet 2026" in acts[0]["body"] and "900" in acts[0]["body"]


def test_new_digest_and_changed_metrics_take_effect(client):
    cat = dict(CATEGORY)
    cat["digest"] = CATEGORY["digest"] + [{"id": "d_new", "title": "Brand new finding", "source": "BDJ 2026", "trial_n": 333}]
    assert push(client, "category", "dentists", cat, 2).status_code == 200
    from conftest import trig
    assert push(client, "trigger", "t_new", trig("t_new", "research_digest", payload={"top_item_id": "d_new"})).status_code == 200
    a = tick(client, ["t_new"])[0]
    assert "BDJ 2026" in a["body"] and "333" in a["body"]
    from conftest import MERCHANT
    import copy
    m2 = copy.deepcopy(MERCHANT); m2["performance"]["ctr"] = 0.05
    push(client, "merchant", "m_001", m2, 2)
    a = tick(client, ["t_perf"])[0]
    assert "5%" in a["body"] and "1.8%" not in a["body"]


def test_new_customer_and_missing_customer(client):
    from conftest import CUSTOMER, trig
    import copy
    c2 = copy.deepcopy(CUSTOMER); c2["customer_id"] = "c_new"; c2["identity"]["name"] = "Anil"
    push(client, "customer", "c_new", c2)
    push(client, "trigger", "t_r2", trig("t_r2", "recall_due", scope="customer", customer="c_new",
                                         payload={"service_due": "cleaning", "last_service_date": "2025-11-12"}))
    assert "Anil" in tick(client, ["t_r2"])[0]["body"]
    push(client, "trigger", "t_r3", trig("t_r3", "recall_due", scope="customer", customer="ghost", payload={"service_due": "x"}))
    assert tick(client, ["t_r3"]) == []


def test_consent_and_reminder_gate(client):
    from conftest import CUSTOMER, trig
    import copy
    c = copy.deepcopy(CUSTOMER); c["consent"]["scope"] = []
    push(client, "customer", "c_001", c, 2)
    assert tick(client, ["t_recall"]) == []
    c = copy.deepcopy(CUSTOMER); c["preferences"]["reminder_opt_in"] = False
    push(client, "customer", "c_001", c, 3)
    assert tick(client, ["t_recall"]) == []


def test_max_20_actions(client):
    from conftest import trig
    ids = []
    for i in range(30):
        tid = f"t_bulk{i}"
        push(client, "trigger", tid, trig(tid, "perf_dip", payload={"metric": "calls", "delta_pct": -0.3, "window": "7d"}, urgency=i % 5))
        ids.append(tid)
    assert len(tick(client, ids)) == 20


def test_missing_fields_leave_facts_out(client):
    from conftest import trig
    push(client, "trigger", "t_partial", trig("t_partial", "perf_dip", payload={"metric": "calls", "delta_pct": -0.5}))
    a = tick(client, ["t_partial"])[0]["body"]
    assert "50%" in a and "baseline" not in a and "last" not in a.split("calls")[1][:5]


def test_teardown_wipes_state(client):
    r = client.post("/v1/teardown")
    assert r.status_code == 200
    assert r.json()["status"] == "wiped"
    assert sum(client.get("/v1/healthz").json()["contexts_loaded"].values()) == 0


def test_manual_test_page_served(client):
    r = client.get("/test")
    assert r.status_code == 200
    assert "Send shop data and start chat" in r.text
