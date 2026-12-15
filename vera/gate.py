"""Deterministic send gate. Runs at tick time; the LLM cannot override it."""
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Set

from .util import parse_dt


@dataclass
class GateResult:
    ok: bool
    reason: str = ""


def norm_trigger(trigger: dict) -> dict:
    """Accept both documented shapes: merchant_id/customer_id at top level or inside payload."""
    t = dict(trigger)
    payload = t.get("payload") if isinstance(t.get("payload"), dict) else {}
    t["payload"] = payload
    if not t.get("merchant_id") and isinstance(payload.get("merchant_id"), str):
        t["merchant_id"] = payload["merchant_id"]
    if not t.get("customer_id") and isinstance(payload.get("customer_id"), str):
        t["customer_id"] = payload["customer_id"]
    return t


def check(trigger: dict, merchant: Optional[dict], category: Optional[dict], customer: Optional[dict],
          now: Optional[datetime], used_keys: Set[str], opted_out_merchants: Set[str],
          opted_out_customers: Set[str]) -> GateResult:
    if not isinstance(trigger.get("id"), str) or not trigger.get("kind") or not trigger.get("merchant_id"):
        return GateResult(False, "invalid_trigger")
    if merchant is None:
        return GateResult(False, "unknown_merchant")
    if category is None:
        return GateResult(False, "unknown_category")
    customer_facing = trigger.get("scope") == "customer"
    if customer_facing:
        if customer is None or customer.get("merchant_id") != trigger["merchant_id"]:
            return GateResult(False, "unknown_customer")
    exp = parse_dt(trigger.get("expires_at"))
    if exp is not None and now is not None and exp < now:
        return GateResult(False, "expired")
    if trigger["merchant_id"] in opted_out_merchants:
        return GateResult(False, "merchant_opted_out")
    if customer_facing:
        cid = customer.get("customer_id")
        if cid in opted_out_customers:
            return GateResult(False, "customer_opted_out")
        consent = (customer.get("consent") or {}).get("scope")
        if not isinstance(consent, list) or not consent:
            return GateResult(False, "no_consent")
        if (customer.get("preferences") or {}).get("reminder_opt_in") is False:
            return GateResult(False, "customer_reminders_off")
    key = trigger.get("suppression_key")
    if isinstance(key, str) and key and key in used_keys:
        return GateResult(False, "suppression_key_used")
    return GateResult(True)
