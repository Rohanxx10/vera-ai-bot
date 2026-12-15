"""The 5 documented endpoints plus the optional POST /v1/teardown."""
import asyncio
import json
import time
from datetime import datetime, timezone
from typing import Any, List, Optional

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

from . import gate
from .composer import compose_message
from .config import load_settings
from .replies import handle_reply
from .selector import select
from .state import AppState, ConvState
from .testpage import TEST_PAGE
from .store import SCOPES
from .util import parse_dt

app = FastAPI(title="Vera bot", docs_url=None, redoc_url=None)
STATE = AppState(load_settings())


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _read_json(request: Request) -> Optional[dict]:
    try:
        raw = await request.body()
        if len(raw) > 500_000:
            return None
        obj = json.loads(raw or b"{}")
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


@app.get("/v1/healthz")
async def healthz() -> dict:
    return {"status": "ok", "uptime_seconds": int(time.time() - STATE.started),
            "contexts_loaded": STATE.store.counts()}


@app.get("/v1/metadata")
async def metadata() -> dict:
    s = STATE.settings
    return {"team_name": s.team_name,
            "team_members": [m.strip() for m in s.team_members.split(",") if m.strip()],
            "model": s.model if STATE.llm.enabled else "template-fallback (no LLM key set)",
            "approach": "Deterministic selector + gate; Groq LLM composes from one anchor fact; "
                        "deterministic validator; one retry; template fallback.",
            "contact_email": s.contact_email, "version": "1.0.0",
            "submitted_at": datetime.fromtimestamp(STATE.started, timezone.utc).isoformat()}


@app.get("/test", response_class=HTMLResponse)
async def test_page() -> str:
    """Optional manual test page (not part of the judge contract)."""
    return TEST_PAGE


@app.post("/v1/teardown")
async def teardown() -> dict:
    """Optional: the judge calls this at the end of a test. Wipe all state."""
    STATE.reset()
    return {"status": "wiped", "contexts_loaded": STATE.store.counts()}


@app.post("/v1/context")
async def context(request: Request) -> JSONResponse:
    body = await _read_json(request)
    if body is None:
        return JSONResponse({"accepted": False, "reason": "malformed_request",
                             "details": "body must be a JSON object under 500KB"}, status_code=400)
    scope, cid, version, payload = body.get("scope"), body.get("context_id"), body.get("version"), body.get("payload")
    if scope not in SCOPES:
        return JSONResponse({"accepted": False, "reason": "invalid_scope",
                             "details": f"scope must be one of {list(SCOPES)}"}, status_code=400)
    if (not isinstance(cid, str) or not cid or isinstance(version, bool) or not isinstance(version, int)
            or not isinstance(payload, dict)):
        return JSONResponse({"accepted": False, "reason": "malformed_request",
                             "details": "context_id (string), version (int) and payload (object) are required"},
                            status_code=400)
    ok, current = STATE.store.put(scope, cid, version, payload)
    if not ok:
        return JSONResponse({"accepted": False, "reason": "stale_version", "current_version": current},
                            status_code=409)
    return JSONResponse({"accepted": True, "ack_id": f"ack_{scope}_{cid}_v{version}", "stored_at": _iso_now()})


def _skip(reason: str, tid: str) -> None:
    STATE.skip_log.append(f"{_iso_now()} {tid}: {reason}")


@app.post("/v1/tick")
async def tick(request: Request) -> JSONResponse:
    started = time.monotonic()
    try:
        return JSONResponse(await _tick(request, started))
    except Exception as e:          # never crash: an empty list is valid
        _skip(f"tick error {type(e).__name__}", "-")
        return JSONResponse({"actions": []})


async def _tick(request: Request, started: float) -> dict:
    s = STATE.settings
    body = await _read_json(request) or {}
    now = parse_dt(body.get("now"))
    raw_ids = body.get("available_triggers")
    ids: List[str] = []
    for t in raw_ids if isinstance(raw_ids, list) else []:
        if isinstance(t, str) and t not in ids:
            ids.append(t)

    prepared: List[dict] = []
    reserved: set = set()
    for idx, tid in enumerate(ids):
        raw = STATE.store.get("trigger", tid)
        if raw is None:
            _skip("unknown_trigger", tid)
            continue
        trig = gate.norm_trigger(raw)
        if not isinstance(trig.get("id"), str):
            trig["id"] = tid
        merchant = STATE.store.get("merchant", trig.get("merchant_id") or "")
        category = STATE.store.get("category", (merchant or {}).get("category_slug") or "")
        cust_id = trig.get("customer_id")
        customer = STATE.store.get("customer", cust_id) if isinstance(cust_id, str) else None
        res = gate.check(trig, merchant, category, customer, now, STATE.used_keys | reserved,
                         STATE.opted_out_merchants, STATE.opted_out_customers)
        if not res.ok:
            _skip(res.reason, tid)
            continue
        conv_id = f"conv_{trig['merchant_id']}_{tid}"
        if conv_id in STATE.conversations:
            _skip("conversation_exists", tid)
            continue
        customer_facing = trig.get("scope") == "customer" and customer is not None
        hist_key = f"{trig['merchant_id']}|{cust_id}" if customer_facing else trig["merchant_id"]
        prev = list(STATE.sent_bodies.get(hist_key, []))
        if not customer_facing:
            prev += [h.get("body", "") for h in (merchant.get("conversation_history") or [])
                     if isinstance(h, dict) and h.get("from") == "vera" and isinstance(h.get("body"), str)]
        sup = trig.get("suppression_key")
        if isinstance(sup, str) and sup:
            reserved.add(sup)
        urgency = trig.get("urgency") if isinstance(trig.get("urgency"), (int, float)) else 0
        prepared.append(dict(idx=idx, urgency=urgency, trigger=trig, merchant=merchant, category=category,
                             customer=customer, conv_id=conv_id, hist_key=hist_key, prev=prev,
                             customer_facing=customer_facing))

    prepared.sort(key=lambda p: (-p["urgency"], p["idx"]))
    prepared = prepared[: s.max_actions]

    hard_stop = started + s.tick_budget
    compose_deadline = hard_stop - 1.0
    sem = asyncio.Semaphore(8)

    async def one(p: dict):
        async with sem:
            versions = (STATE.store.version("category", p["merchant"].get("category_slug", "")),
                        STATE.store.version("merchant", p["trigger"]["merchant_id"]),
                        STATE.store.version("customer", p["customer"].get("customer_id")) if p["customer"] else None,
                        STATE.store.version("trigger", p["trigger"]["id"]))
            return await compose_message(
                STATE.deps, p["category"], p["merchant"], p["trigger"], p["customer"], live=True,
                allow_placeholder_fallback=s.live_placeholder_fallback, prev_bodies=p["prev"],
                is_first=not p["prev"], deadline=compose_deadline, versions=versions)

    tasks = [asyncio.ensure_future(one(p)) for p in prepared]
    if tasks:
        await asyncio.wait(tasks, timeout=max(0.1, hard_stop - time.monotonic()))
    actions: List[dict] = []
    for p, task in zip(prepared, tasks):
        tid = p["trigger"]["id"]
        if not task.done():
            task.cancel()
            _skip("compose_timeout", tid)
            continue
        if task.exception() is not None:
            _skip(f"compose_error {type(task.exception()).__name__}", tid)
            continue
        c = task.result()
        if c is None:
            _skip("no_verifiable_anchor", tid)
            continue
        if c.errors:
            _skip("validator_failed: " + c.errors[0], tid)
            continue
        trig = p["trigger"]
        actions.append({
            "conversation_id": p["conv_id"], "merchant_id": trig["merchant_id"],
            "customer_id": trig.get("customer_id") if p["customer_facing"] else None,
            "send_as": c.send_as, "trigger_id": tid, "template_name": c.template_name,
            "template_params": c.template_params, "body": c.body, "cta": c.cta,
            "suppression_key": c.suppression_key, "rationale": c.rationale})
        STATE.used_keys.add(c.suppression_key)
        anchor = select(p["category"], p["merchant"], trig, p["customer"],
                        allow_context_fallback=s.live_placeholder_fallback)
        conv = ConvState(conversation_id=p["conv_id"], merchant_id=trig["merchant_id"],
                         customer_id=trig.get("customer_id") if p["customer_facing"] else None,
                         send_as=c.send_as, bot_bodies=[c.body])
        if anchor is not None:
            conv.topic, conv.facts = anchor.topic, anchor.facts_dict()
            conv.summary = " ".join(anchor.parts[:2])
            conv.slots = list(anchor.slots)
        STATE.conversations[p["conv_id"]] = conv
        STATE.sent_bodies.setdefault(p["hist_key"], []).append(c.body)
    return {"actions": actions}


@app.post("/v1/reply")
async def reply(request: Request) -> JSONResponse:
    started = time.monotonic()
    body = await _read_json(request) or {}
    try:
        deadline = started + STATE.settings.reply_budget - 1.0
        out = await asyncio.wait_for(handle_reply(STATE, body, deadline), timeout=STATE.settings.reply_budget)
    except Exception as e:
        out = {"action": "wait", "wait_seconds": 1800,
               "rationale": f"Internal issue ({type(e).__name__}); backing off instead of guessing."}
    return JSONResponse(out)
