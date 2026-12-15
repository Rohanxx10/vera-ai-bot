import dataclasses
import time

import httpx

import vera.api as api
from conftest import push, tick, trig
from vera.api import STATE
from vera.llm import LLMClient


def bulk(client, n=20):
    ids = []
    for i in range(n):
        tid = f"t_load{i}"
        push(client, "trigger", tid, trig(tid, "perf_dip", payload={"metric": "calls", "delta_pct": -0.3, "window": f"{i + 1}d"}))
        ids.append(tid)
    return ids


def set_budget(tick_budget=3.0):
    STATE.settings = dataclasses.replace(STATE.settings, tick_budget=tick_budget)


def test_slow_llm_20_triggers_return_in_time_with_fallback(client):
    import asyncio

    async def slow(request):
        await asyncio.sleep(30)
        return httpx.Response(200, json={})
    STATE.llm = LLMClient("k", "m", "http://g.test/v1", 1.0, transport=httpx.MockTransport(slow))
    set_budget(3.0)
    ids = bulk(client)
    t0 = time.monotonic()
    acts = tick(client, ids)
    elapsed = time.monotonic() - t0
    assert elapsed < 3.5, elapsed
    assert len(acts) == 20 and all(a["body"].strip() for a in acts)


def test_failing_llm_20_triggers_fast(client):
    STATE.llm = LLMClient("k", "m", "http://g.test/v1", 1.0,
                          transport=httpx.MockTransport(lambda r: httpx.Response(503, text="down")))
    t0 = time.monotonic()
    acts = tick(client, bulk(client))
    assert time.monotonic() - t0 < 2.0 and len(acts) == 20


def test_hung_compose_returns_what_is_finished(client, monkeypatch):
    import asyncio
    real = api.compose_message

    async def sometimes_hang(deps, cat, mer, trg, cust, **kw):
        if trg["id"] in ("t_load0", "t_load1"):
            await asyncio.sleep(60)
        return await real(deps, cat, mer, trg, cust, **kw)
    monkeypatch.setattr(api, "compose_message", sometimes_hang)
    set_budget(2.0)
    t0 = time.monotonic()
    acts = tick(client, bulk(client))
    assert time.monotonic() - t0 < 2.6
    assert len(acts) == 18 and not {"t_load0", "t_load1"} & {a["trigger_id"] for a in acts}
    # the unfinished two were not consumed: they can be sent on a later tick
    monkeypatch.setattr(api, "compose_message", real)
    assert {a["trigger_id"] for a in tick(client, ["t_load0", "t_load1"])} == {"t_load0", "t_load1"}


def test_healthz_is_instant(client):
    t0 = time.monotonic()
    client.get("/v1/healthz")
    assert time.monotonic() - t0 < 0.2
