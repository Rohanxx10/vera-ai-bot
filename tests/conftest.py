import copy
import os
import sys

import pytest

os.environ["VERA_DOTENV"] = "0"  # tests must never read a real .env

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from fastapi.testclient import TestClient  # noqa: E402

from vera.api import STATE, app  # noqa: E402
from vera.llm import LLMClient  # noqa: E402

CATEGORY = {
    "slug": "dentists", "display_name": "Dentists",
    "voice": {"tone": "peer_clinical", "register": "respectful", "code_mix": "hindi_english_natural",
              "vocab_allowed": ["fluoride"], "salutation_examples": ["Dr. {first_name}", "Doc"],
              "vocab_taboo": ["guaranteed", "100% safe", "completely cure", "miracle",
                              "FDA-approved (use only when actually applicable)"],
              "tone_examples": ["Dr. Meera, a quick one."]},
    "offer_catalog": [{"id": "o1", "title": "Dental Cleaning @ \u20b9299", "value": "299"}],
    "peer_stats": {"avg_ctr": 0.03, "avg_rating": 4.4, "avg_views_30d": 1800},
    "digest": [{"id": "d_fluoride", "kind": "research", "title": "3-month fluoride varnish recall outperforms 6-month",
                "source": "JIDA Oct 2026, p.14", "trial_n": 2100, "patient_segment": "high_risk_adults",
                "summary": "Fluoride study"}],
    "seasonal_beats": [], "trend_signals": [],
}
MERCHANT = {
    "merchant_id": "m_001", "category_slug": "dentists",
    "identity": {"name": "Dr. Meera's Dental Clinic", "city": "Delhi", "locality": "Lajpat Nagar",
                 "languages": ["en", "hi"], "owner_first_name": "Meera", "verified": True},
    "subscription": {"status": "active", "plan": "Pro", "days_remaining": 82},
    "performance": {"window_days": 30, "views": 2410, "calls": 18, "directions": 45, "ctr": 0.021, "leads": 9},
    "offers": [{"id": "o1", "title": "Dental Cleaning @ \u20b9299", "status": "active"}],
    "conversation_history": [], "customer_aggregate": {"total_unique_ytd": 540}, "signals": [],
}
MERCHANT_EN = copy.deepcopy(MERCHANT)
MERCHANT_EN["merchant_id"] = "m_002"
MERCHANT_EN["identity"].update({"name": "Smile Care", "languages": ["en"], "owner_first_name": "Ravi"})
CUSTOMER = {
    "customer_id": "c_001", "merchant_id": "m_001",
    "identity": {"name": "Priya", "language_pref": "hi-en mix", "age_band": "25-35"},
    "relationship": {"last_visit": "2026-05-12", "visits_total": 4},
    "state": "lapsed_soft", "preferences": {"channel": "whatsapp", "reminder_opt_in": True},
    "consent": {"opted_in_at": "2025-11-01", "scope": ["recall_reminders"]},
}


def trig(tid, kind, scope="merchant", payload=None, merchant="m_001", customer=None, urgency=3,
         sup=None, expires="2026-12-31T23:59:59+05:30", top_level_merchant=True):
    t = {"id": tid, "scope": scope, "kind": kind, "source": "external", "payload": payload or {},
         "urgency": urgency, "suppression_key": sup or f"{kind}:{tid}", "expires_at": expires}
    if top_level_merchant:
        t["merchant_id"] = merchant
        t["customer_id"] = customer
    else:
        t["payload"] = dict(t["payload"], merchant_id=merchant)
    return t


TRIGGERS = {
    "t_digest": trig("t_digest", "research_digest", payload={"category": "dentists", "top_item_id": "d_fluoride"}),
    "t_perf": trig("t_perf", "perf_dip", payload={"metric": "calls", "delta_pct": -0.5, "window": "7d", "vs_baseline": 12}),
    "t_recall": trig("t_recall", "recall_due", scope="customer", customer="c_001", payload={
        "service_due": "6_month_cleaning", "last_service_date": "2025-11-12", "due_date": "2026-05-12",
        "available_slots": [{"iso": "2026-11-05T18:00:00+05:30", "label": "Wed 5 Nov, 6pm"},
                            {"iso": "2026-11-06T17:00:00+05:30", "label": "Thu 6 Nov, 5pm"}]}),
    "t_placeholder": trig("t_placeholder", "perf_spike", payload={"placeholder": True, "metric_or_topic": "perf_spike"}),
    "t_unknown": trig("t_unknown", "brand_new_kind", payload={"thing": "launch", "count": 7}),
    "t_expired": trig("t_expired", "perf_dip", payload={"metric": "calls", "delta_pct": -0.2, "window": "7d"},
                      expires="2026-04-01T00:00:00+05:30"),
    "t_inline": trig("t_inline", "research_digest", top_level_merchant=False, payload={
        "top_item": {"id": "x", "title": "Inline study title", "source": "Lancet 2026", "trial_n": 900}}),
}


def push(client, scope, cid, payload, version=1):
    return client.post("/v1/context", json={"scope": scope, "context_id": cid, "version": version,
                                            "payload": payload, "delivered_at": "2026-04-26T10:00:00Z"})


@pytest.fixture()
def client():
    STATE.reset()
    STATE.llm = LLMClient("", "m", "http://x", 1.0)        # LLM disabled: template path
    c = TestClient(app)
    push(c, "category", "dentists", CATEGORY)
    push(c, "merchant", "m_001", MERCHANT)
    push(c, "merchant", "m_002", MERCHANT_EN)
    push(c, "customer", "c_001", CUSTOMER)
    for tid, t in TRIGGERS.items():
        push(c, "trigger", tid, t)
    return c


def tick(client, ids, now="2026-04-26T10:35:00Z"):
    r = client.post("/v1/tick", json={"now": now, "available_triggers": ids})
    assert r.status_code == 200
    return r.json()["actions"]
