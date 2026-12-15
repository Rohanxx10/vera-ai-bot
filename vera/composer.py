"""Message composer: LLM (Groq) writes from the selected anchor; validator checks it;
one retry; then a deterministic template fallback. Rationale is built from the anchor,
so it is true by construction."""
import asyncio
import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

from .ctx import active_offers, customer_name, merchant_name, salutation, target_lang, taboo_phrases
from .gate import norm_trigger
from .llm import LLMClient, LLMError
from .selector import Anchor, select
from .util import norm_num, norm_text, numbers_in
from .validator import ValCtx, validate

PROMPT_VERSION = "v1"

SYSTEM_PROMPT = """You write ONE WhatsApp message for a merchant-growth assistant. Rules, all mandatory:
1. Use ONLY the facts in FACTS and CONTEXT. Never invent numbers, prices, dates, names, sources, offers, results or competitors. If a fact is missing, leave it out.
2. Open with the trigger fact (why now), using its real numbers. Prefer a service-plus-price from active offers over percentage discounts.
3. Exactly one call to action, and it is the last sentence. Follow CTA_INSTRUCTION.
4. Follow the VOICE tone and register. Never use words listed in AVOID_WORDS.
5. Write in LANGUAGE. Keep it short (2-4 sentences). No URLs. No emojis. No headings or lists.
6. Do not re-introduce yourself unless IS_FIRST_MESSAGE is true and AUDIENCE is customer (then say which business is writing).
7. Be neutral about customers: no assumptions about their health, appearance or money; no guilt; no false urgency.
8. If MUST_CITE_SOURCE is set, name that source in the message.
9. Do not repeat any text from PREVIOUS_MESSAGES.
Return JSON only: {"body": "<the message>"}"""

CTA_INSTRUCTIONS = {
    "binary_yes_no": "End with one yes/no ask, for example a single yes/no question or 'Reply YES'.",
    "open_ended": "End with one open question or one 'reply with ...' ask.",
    "multi_choice_slot": "End by offering the SLOTS as 'Reply 1 for <slot>, 2 for <slot>' and invite another time.",
    "none": "Do not ask anything. No question mark, no 'reply'.",
}


@dataclass
class Deps:
    llm: LLMClient
    cache: Dict[str, str] = field(default_factory=dict)


@dataclass
class Composed:
    body: str
    cta: str
    send_as: str
    suppression_key: str
    rationale: str
    template_name: str
    template_params: List[str]
    origin: str                      # 'llm' | 'fallback'
    errors: List[str]                # validator errors still present (empty = clean)

    def contract(self) -> dict:
        return {"body": self.body, "cta": self.cta, "send_as": self.send_as,
                "suppression_key": self.suppression_key, "rationale": self.rationale}


# ---------------------------------------------------------------- allowlists
def _floats(obj: Any, out: Set[str]) -> None:
    if isinstance(obj, float) and abs(obj) <= 1.5:
        pct = abs(obj) * 100
        out.add(norm_num(f"{pct:.1f}"))
        out.add(norm_num(f"{round(pct)}"))
    elif isinstance(obj, dict):
        for v in obj.values():
            _floats(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _floats(v, out)


def build_allowlists(category: dict, merchant: dict, trigger: dict, customer: Optional[dict],
                     anchor: Anchor) -> tuple:
    cat_nums = {k: category.get(k) for k in ("peer_stats", "offer_catalog", "trend_signals", "seasonal_beats")}
    data = [cat_nums, merchant, trigger, customer, anchor.digest, [list(f) for f in anchor.facts], list(anchor.slots)]
    text = json.dumps(data, ensure_ascii=False, default=str)
    numbers = numbers_in(text)
    _floats(data, numbers)
    vocab_text = text + json.dumps(category.get("voice") or {}, ensure_ascii=False) + " ".join(anchor.parts)
    vocab = set(re.findall(r"[a-z]+", vocab_text.lower()))
    return numbers, vocab


# ---------------------------------------------------------------- text builders
def build_fallback(anchor: Anchor, lang: str, customer_facing: bool, salute: str,
                   cust: str, biz: str) -> str:
    ask = anchor.ask_mix if lang == "mix" else anchor.ask_en
    parts = list(anchor.parts)
    if not customer_facing and parts:
        first, _, rest = parts[0].partition(" ")
        if first in {"Your", "You", "You're", "You've", "It's", "It"}:
            parts[0] = first.lower() + (" " + rest if rest else "")
    head = f"Hi {cust}, this is {biz}." if customer_facing else f"{salute},"
    return f"{head} {' '.join(parts)} {ask}"


def rationale_for(anchor: Anchor, lang: str, tone: str) -> str:
    facts = "; ".join(f"{k}: {v}" for k, v in anchor.facts[:6])
    src = "" if anchor.from_trigger else " The trigger payload carried no detail, so the facts come from the merchant/customer record."
    return (f"{anchor.why_now.rstrip('.')}. Facts used: {facts}.{src} "
            f"Voice: {tone or 'category default'}; language: {'Hindi-English mix' if lang == 'mix' else 'English'}; "
            f"CTA type: {anchor.cta}.")


def _llm_user_prompt(anchor: Anchor, category: dict, merchant: dict, customer: Optional[dict],
                     customer_facing: bool, lang: str, salute: str, cust: str, taboos: List[str],
                     prev_bodies: List[str], is_first: bool, errors: List[str]) -> str:
    voice = category.get("voice") or {}
    perf = merchant.get("performance") or {}
    ident = merchant.get("identity") or {}
    ctx: Dict[str, Any] = {
        "business": merchant_name(merchant), "locality": ident.get("locality"), "city": ident.get("city"),
        "category": category.get("display_name") or category.get("slug"),
        "active_offers": active_offers(merchant),
        "performance_30d": {k: perf.get(k) for k in ("views", "calls", "directions", "ctr", "leads") if k in perf},
        "peer_stats": {k: (category.get("peer_stats") or {}).get(k) for k in ("avg_ctr", "avg_rating")},
    }
    if customer_facing and customer:
        rel = customer.get("relationship") or {}
        ctx["customer"] = {"name": cust, "last_visit": rel.get("last_visit"), "visits_total": rel.get("visits_total")}
    payload = {
        "AUDIENCE": "customer" if customer_facing else "merchant",
        "RECIPIENT_NAME": cust if customer_facing else salute,
        "LANGUAGE": "Hindi-English mix, Roman script" if lang == "mix" else "English",
        "VOICE": {k: voice.get(k) for k in ("tone", "register", "code_mix", "vocab_allowed", "tone_examples")},
        "AVOID_WORDS": taboos,
        "TRIGGER": {"kind": anchor.kind, "why_now": anchor.why_now},
        "FACTS": dict(anchor.facts),
        "MUST_CITE_SOURCE": anchor.source,
        "CTA_INSTRUCTION": CTA_INSTRUCTIONS.get(anchor.cta, CTA_INSTRUCTIONS["open_ended"]),
        "SLOTS": list(anchor.slots),
        "CONTEXT": ctx,
        "IS_FIRST_MESSAGE": is_first,
        "PREVIOUS_MESSAGES": prev_bodies[-3:],
    }
    if errors:
        payload["PREVIOUS_ATTEMPT_REJECTED_FOR"] = errors
    return json.dumps(payload, ensure_ascii=False, default=str)


# ---------------------------------------------------------------- main entry
async def compose_message(deps: Deps, category: dict, merchant: dict, trigger_raw: dict,
                          customer: Optional[dict], *, live: bool, allow_placeholder_fallback: bool,
                          prev_bodies: List[str], is_first: bool, deadline: float,
                          versions: tuple = ()) -> Optional[Composed]:
    trigger = norm_trigger(trigger_raw)
    customer_facing = trigger.get("scope") == "customer" and customer is not None
    anchor = select(category, merchant, trigger, customer,
                    allow_context_fallback=(not live) or allow_placeholder_fallback)
    if anchor is None:
        return None
    lang = target_lang(merchant, customer if customer_facing else None)
    taboos = taboo_phrases(category)
    numbers, vocab = build_allowlists(category, merchant, trigger, customer if customer_facing else None, anchor)
    numbers |= numbers_in(" ".join(v for _, v in anchor.facts))
    prev_norms = {norm_text(b) for b in prev_bodies}
    must = [re.sub(r"[^a-z0-9]", "", anchor.source.lower())] if anchor.source else []
    vctx = ValCtx(allowed_numbers=numbers, vocab=vocab, taboos=taboos, lang=lang, cta=anchor.cta,
                  is_first=is_first, prev_norms=prev_norms, customer_facing=customer_facing,
                  must_include=must, key_tokens=list(anchor.key_tokens))

    salute = salutation(category, merchant)
    cust = customer_name(customer) if customer_facing else ""
    biz = merchant_name(merchant)
    tone = (category.get("voice") or {}).get("tone", "")

    body: Optional[str] = None
    origin = "fallback"
    errors: List[str] = []

    if deps.llm.enabled:
        key = hashlib.sha256(json.dumps(
            [PROMPT_VERSION, deps.llm.model, anchor.kind, list(anchor.facts), list(anchor.slots), lang,
             trigger.get("id"), list(versions), hashlib.sha256("|".join(sorted(prev_norms)).encode()).hexdigest(),
             is_first], default=str).encode()).hexdigest()
        cached = deps.cache.get(key)
        if cached is not None and not validate(cached, vctx):
            body, origin = cached, "llm"
        else:
            for attempt in (1, 2):
                remaining = deadline - time.monotonic()
                if remaining < 0.4:
                    break
                prompt = _llm_user_prompt(anchor, category, merchant, customer, customer_facing, lang,
                                          salute, cust, taboos, prev_bodies, is_first, errors)
                try:
                    out = await asyncio.wait_for(
                        deps.llm.chat_json(SYSTEM_PROMPT, prompt, timeout=min(deps.llm.timeout, remaining)),
                        timeout=min(deps.llm.timeout, remaining) + 0.2)
                except (LLMError, asyncio.TimeoutError):
                    errors = ["llm call failed"]
                    continue
                cand = out.get("body")
                if not isinstance(cand, str):
                    errors = ["llm reply had no body"]
                    continue
                cand = cand.strip()
                errs = validate(cand, vctx)
                if not errs:
                    body, origin = cand, "llm"
                    deps.cache[key] = cand
                    break
                errors = errs

    if body is None:
        body = build_fallback(anchor, lang, customer_facing, salute, cust, biz)
        origin = "fallback"
    final_errors = validate(body, vctx)

    send_as = "merchant_on_behalf" if customer_facing else "vera"
    sup = trigger.get("suppression_key")
    if not isinstance(sup, str) or not sup:
        sup = f"{anchor.kind}:{trigger.get('merchant_id')}:{trigger.get('id')}"
    prefix = "merchant" if customer_facing else "vera"
    params = [cust if customer_facing else salute, anchor.parts[0], anchor.ask_mix if lang == "mix" else anchor.ask_en]
    return Composed(body=body, cta=anchor.cta, send_as=send_as, suppression_key=sup,
                    rationale=rationale_for(anchor, lang, tone), template_name=f"{prefix}_{anchor.kind}_v1",
                    template_params=params, origin=origin, errors=final_errors)


# ---------------------------------------------------------------- documented offline contract
_default: Optional[Deps] = None


def _default_deps() -> Deps:
    global _default
    if _default is None:
        from .config import load_settings
        s = load_settings()
        _default = Deps(LLMClient(s.groq_api_key, s.model, s.base_url, s.llm_timeout))
    return _default


def compose(category: dict, merchant: dict, trigger: dict, customer: Optional[dict] = None) -> dict:
    """compose(category, merchant, trigger, customer=None) -> {body, cta, send_as, suppression_key, rationale}
    Offline use (submission.jsonl). Falls back to merchant/customer facts when the trigger payload has no detail."""
    async def run() -> Optional[Composed]:
        return await compose_message(
            _default_deps(), category, merchant, trigger, customer, live=False, allow_placeholder_fallback=True,
            prev_bodies=[], is_first=True, deadline=time.monotonic() + 25)
    try:
        res = asyncio.run(run())
    except RuntimeError:           # called from inside a running loop
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor(1) as ex:
            res = ex.submit(lambda: asyncio.run(run())).result()
    if res is None:
        t = norm_trigger(trigger)
        sup = t.get("suppression_key") or f"{t.get('kind')}:{t.get('merchant_id')}:{t.get('id')}"
        return {"body": f"{salutation(category, merchant)}, a quick check-in from Vera: want me to look at your profile this week? Reply YES.",
                "cta": "binary_yes_no", "send_as": "vera", "suppression_key": sup,
                "rationale": "No usable facts for this trigger or merchant; sent a plain check-in."}
    return res.contract()
