"""Deterministic anchor selection: for each trigger kind choose the facts to use.

Only keys that exist in the real data are read. Unknown kinds use a generic playbook.
A missing field simply drops that fact; nothing is invented."""
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from .ctx import active_offers, merchant_name
from .util import get_path, parse_dt

DIGEST_KEYS = ("top_item_id", "digest_item_id", "alert_id")


# ---------------------------------------------------------------- formatters
def _clean(v: Any) -> Optional[str]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return None
    s = str(v).strip().rstrip(".").strip()
    return s or None


def f_s(v: Any) -> Optional[str]:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return f_n(v)
    return _clean(v)


def f_h(v: Any) -> Optional[str]:
    s = f_s(v)
    return s.replace("_", " ") if s else None


def f_n(v: Any) -> Optional[str]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, int):
        return f"{v:,}"
    if isinstance(v, float):
        return ("%f" % v).rstrip("0").rstrip(".")
    if isinstance(v, str) and v.strip().replace(",", "").replace(".", "", 1).isdigit():
        return v.strip()
    return None


def f_rs(v: Any) -> Optional[str]:
    n = f_n(v)
    return "\u20b9" + n if n else None


def f_pct(v: Any) -> Optional[str]:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    x = abs(v) * 100
    return (f"{x:.1f}".rstrip("0").rstrip(".")) + "%"


def f_list(v: Any) -> Optional[str]:
    if not isinstance(v, list):
        return None
    items = []
    for it in v:
        s = f_h(it) if isinstance(it, str) else f_n(it)
        if s:
            items.append(s)
    if not items:
        return None
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def f_date(v: Any) -> Optional[str]:
    d = parse_dt(v)
    if d is None:
        return f_s(v)
    return f"{d.day} {d.strftime('%b %Y')}"


def f_time(v: Any) -> Optional[str]:
    d = parse_dt(v)
    if d is None:
        return None
    h12 = d.hour % 12 or 12
    suffix = "am" if d.hour < 12 else "pm"
    return f"{h12}{suffix}" if d.minute == 0 else f"{h12}:{d.minute:02d}{suffix}"


def f_true(v: Any) -> Optional[str]:
    return "yes" if v is True else None


def f_false(v: Any) -> Optional[str]:
    return "yes" if v is False else None


def f_wk(v: Any) -> Optional[str]:
    if v is True:
        return "a weeknight match"
    if v is False:
        return "not a weeknight"
    return None


ASK_TEMPLATES = {
    "what_service_in_demand_this_week": "Which service has been most asked-for this week",
}


def f_askq(v: Any) -> Optional[str]:
    s = f_s(v)
    if not s:
        return None
    return ASK_TEMPLATES.get(s, "What has been most asked-for at your place this week")


FMT: Dict[str, Callable[[Any], Optional[str]]] = {
    "s": f_s, "h": f_h, "n": f_n, "rs": f_rs, "pct": f_pct, "list": f_list,
    "date": f_date, "time": f_time, "true": f_true, "false": f_false, "wk": f_wk, "askq": f_askq,
}


# ---------------------------------------------------------------- anchor
@dataclass(frozen=True, eq=False)
class Anchor:
    kind: str
    from_trigger: bool
    why_now: str
    facts: Tuple[Tuple[str, str], ...]
    parts: Tuple[str, ...]
    ask_en: str
    ask_mix: str
    cta: str
    source: Optional[str]
    key_tokens: Tuple[str, ...]
    topic: str
    slots: Tuple[str, ...] = ()
    digest: Optional[dict] = None

    def facts_dict(self) -> Dict[str, str]:
        return dict(self.facts)


# ---------------------------------------------------------------- helpers
def resolve_digest(category: dict, payload: dict) -> Optional[dict]:
    inline = payload.get("top_item")
    if isinstance(inline, dict):
        return inline
    for key in DIGEST_KEYS:
        ref = payload.get(key)
        if isinstance(ref, str):
            for item in category.get("digest") or []:
                if isinstance(item, dict) and item.get("id") == ref:
                    return item
    return None


def _slot_labels(payload: dict) -> List[str]:
    out: List[str] = []
    for key in ("available_slots", "next_session_options"):
        val = payload.get(key)
        if isinstance(val, list):
            for it in val:
                if isinstance(it, dict) and it.get("label"):
                    out.append(str(it["label"]))
                elif isinstance(it, str) and it:
                    out.append(it.replace("_", " "))
            if out:
                break
    return out[:3]


def _build_x(ctx: dict) -> dict:
    offers = active_offers(ctx["m"])
    x: Dict[str, Any] = {"offer": offers[0] if offers else None, "slots": _slot_labels(ctx["p"])}
    p = ctx["p"]
    now_v, ms = p.get("value_now"), p.get("milestone_value")
    if isinstance(now_v, int) and isinstance(ms, int) and not isinstance(now_v, bool):
        x["gap"] = ms - now_v if ms > now_v else None
        x["crossed"] = True if now_v >= ms else None
    return x


def _slot_ask(x: dict) -> Tuple[str, str, str]:
    s = x.get("slots") or []
    if len(s) >= 2:
        pairs_en = ", ".join(f"{i + 1} for {lab}" for i, lab in enumerate(s))
        pairs_mix = " ya ".join(f"{i + 1} for {lab}" for i, lab in enumerate(s))
        return (f"Reply {pairs_en}, or tell us a time that suits you.",
                f"Reply {pairs_mix}, ya koi aur time bata dijiye.", "multi_choice_slot")
    if len(s) == 1:
        return (f"Reply YES to book {s[0]}, or tell us a time that suits you.",
                f"{s[0]} ke liye YES likh dijiye, ya koi aur time bata dijiye.", "binary_yes_no")
    return ("Tell us a day and time that suits you and we'll book it.",
            "Aapko kaunsa din aur time theek rahega, bata dijiye, hum book kar denge.", "open_ended")


def _milestone_ask(x: dict) -> Tuple[str, str]:
    if x.get("crossed"):
        return ("Want me to draft a short post to mark it?",
                "Kahein toh main ise celebrate karne ke liye ek chhota post draft kar dun?")
    return ("Want me to draft something to help you get there?",
            "Kahein toh main wahan tak pahunchne ke liye kuch draft kar dun?")


# ---------------------------------------------------------------- specs
# facts: (name, "scope:dotted.path", formatter). scopes: p payload, d digest item,
# m merchant, c customer, k category, x derived.  parts: (needed fact names, template).
def _p(name: str, path: str, fmt: str = "s") -> Tuple[str, str, str]:
    return (name, path, fmt)


SPECS: Dict[str, dict] = {
    "research_digest": dict(
        cta="open_ended", topic="abstract and patient WhatsApp", must_source=True,
        facts=[_p("title", "d:title"), _p("source", "d:source"), _p("n", "d:trial_n", "n"),
               _p("seg", "d:patient_segment", "h")],
        parts=[(("source", "title"), "{source}: {title}."), (("n",), "It is a {n}-patient study."),
               (("seg",), "Most relevant to your {seg}.")],
        ask=("Want me to pull the abstract and draft a patient-facing WhatsApp you can share?",
             "Kahein toh main abstract nikal kar patient-facing WhatsApp draft kar dun?")),
    "regulation_change": dict(
        cta="binary_yes_no", topic="compliance checklist", must_source=True,
        facts=[_p("title", "d:title"), _p("source", "d:source"), _p("deadline", "p:deadline_iso", "date"),
               _p("action", "d:actionable")],
        parts=[(("title",), "{title}."), (("source",), "Source: {source}."),
               (("deadline",), "Deadline: {deadline}."), (("action",), "Suggested step: {action}.")],
        ask=("Want me to draft a one-page checklist for this?",
             "Kahein toh main iska ek-page checklist draft kar dun?")),
    "cde_opportunity": dict(
        cta="binary_yes_no", topic="event reminder", must_source=False,
        facts=[_p("title", "d:title"), _p("source", "d:source"), _p("credits", "p:credits", "n"),
               _p("fee", "p:fee", "h")],
        parts=[(("title",), "{title}."), (("credits", "fee"), "{credits} CDE credits, {fee}."),
               (("source",), "Source: {source}.")],
        ask=("Want me to save the details and remind you before it starts?",
             "Kahein toh main details save kar dun aur start se pehle yaad dila dun?")),
    "supply_alert": dict(
        cta="binary_yes_no", topic="customer notice and pickup checklist", must_source=True,
        facts=[_p("title", "d:title"), _p("source", "d:source"), _p("mol", "p:molecule", "h"),
               _p("batches", "p:affected_batches", "list"), _p("mfr", "p:manufacturer"),
               _p("chronic", "m:customer_aggregate.chronic_rx_count", "n")],
        parts=[(("title",), "{title}."), (("batches", "mfr"), "Affected batches: {batches} ({mfr})."),
               (("source",), "Source: {source}."),
               (("chronic",), "You have {chronic} chronic-Rx customers on file.")],
        ask=("Want me to draft a customer notice and a replacement-pickup checklist?",
             "Kahein toh main customer notice aur replacement-pickup checklist draft kar dun?")),
    "perf_dip": dict(
        cta="binary_yes_no", topic="review of what changed", must_source=False,
        facts=[_p("metric", "p:metric", "h"), _p("delta", "p:delta_pct", "pct"), _p("window", "p:window"),
               _p("base", "p:vs_baseline", "n"), _p("ctr", "m:performance.ctr", "pct"),
               _p("peer", "k:peer_stats.avg_ctr", "pct")],
        parts=[(("metric", "delta", "window"), "Your {metric} are down {delta} over the last {window}."),
               (("metric", "delta", "!window"), "Your {metric} are down {delta}."),
               (("base",), "The baseline was {base}."),
               (("ctr", "peer"), "Your CTR is {ctr} against a peer median of {peer}.")],
        ask=("Want me to check what changed and suggest two quick fixes?",
             "Kahein toh main dekh lun ki kya badla aur do quick fix bata dun?")),
    "perf_spike": dict(
        cta="binary_yes_no", topic="follow-up post", must_source=False,
        facts=[_p("metric", "p:metric", "h"), _p("delta", "p:delta_pct", "pct"), _p("window", "p:window"),
               _p("driver", "p:likely_driver", "h"), _p("base", "p:vs_baseline", "n")],
        parts=[(("metric", "delta", "window"), "Your {metric} are up {delta} over the last {window}."),
               (("metric", "delta", "!window"), "Your {metric} are up {delta}."),
               (("driver",), "Likely driver: {driver}."), (("base",), "The baseline was {base}.")],
        ask=("Want me to build on it with a follow-up post?",
             "Kahein toh main ise aage badhane ke liye ek follow-up post draft kar dun?")),
    "seasonal_perf_dip": dict(
        cta="binary_yes_no", topic="retention push", must_source=False,
        facts=[_p("metric", "p:metric", "h"), _p("delta", "p:delta_pct", "pct"), _p("window", "p:window"),
               _p("note", "p:season_note", "h"), _p("expected", "p:is_expected_seasonal", "true"),
               _p("members", "m:customer_aggregate.total_active_members", "n")],
        parts=[(("metric", "delta", "window"), "Your {metric} are down {delta} over the last {window}."),
               (("metric", "delta", "!window"), "Your {metric} are down {delta}."),
               (("expected", "note"), "That matches the expected {note} lull."),
               (("members",), "You have {members} active members to focus on.")],
        ask=("Want me to draft a retention push for your current members?",
             "Kahein toh main current members ke liye retention push draft kar dun?")),
    "milestone_reached": dict(
        cta="binary_yes_no", topic="draft", must_source=False,
        facts=[_p("metric", "p:metric", "h"), _p("now", "p:value_now", "n"), _p("ms", "p:milestone_value", "n"),
               _p("gap", "x:gap", "n"), _p("crossed", "x:crossed", "true")],
        parts=[(("now", "metric", "ms", "gap"), "You're at {now} {metric}, just {gap} short of {ms}."),
               (("crossed", "metric", "ms"), "You've crossed {ms} {metric}.")],
        ask=_milestone_ask),
    "dormant_with_vera": dict(
        cta="open_ended", topic="post", must_source=False,
        facts=[_p("days", "p:days_since_last_merchant_message", "n"), _p("topic", "p:last_topic", "h")],
        parts=[(("days", "topic"), "It's been {days} days since we last spoke (last topic: {topic}).")],
        ask=("Quick question: what is the one thing you'd like more customers for this week?",
             "Ek sawaal: is hafte aap kis cheez ke liye zyada customers chahte hain?")),
    "review_theme_emerged": dict(
        cta="binary_yes_no", topic="reply draft", must_source=False,
        facts=[_p("theme", "p:theme", "h"), _p("occ", "p:occurrences_30d", "n"), _p("trend", "p:trend", "h"),
               _p("quote", "p:common_quote")],
        parts=[(("occ", "theme"), "{occ} reviews in the last 30 days mention {theme}."),
               (("trend",), "The trend is {trend}."), (("quote",), 'A typical comment: "{quote}".')],
        ask=("Want me to draft a reply to those reviews and a fix note for your team?",
             "Kahein toh main un reviews ka reply aur team ke liye fix note draft kar dun?")),
    "competitor_opened": dict(
        cta="binary_yes_no", topic="comparison", must_source=False,
        facts=[_p("name", "p:competitor_name"), _p("km", "p:distance_km", "n"),
               _p("opened", "p:opened_date", "date"), _p("theirs", "p:their_offer"), _p("offer", "x:offer")],
        parts=[(("name", "km"), "{name} opened {km} km from you."), (("opened",), "It opened on {opened}."),
               (("theirs",), "Their offer: {theirs}."), (("offer",), "Your active offer: {offer}.")],
        ask=("Want me to compare their offer against yours and suggest a response?",
             "Kahein toh main unka offer aapke offer se compare karke response suggest kar dun?")),
    "festival_upcoming": dict(
        cta="binary_yes_no", topic="festival post", must_source=False,
        facts=[_p("festival", "p:festival"), _p("date", "p:date", "date"), _p("days", "p:days_until", "n"),
               _p("offer", "x:offer")],
        parts=[(("festival", "days"), "{festival} is {days} days away."), (("date",), "Date: {date}."),
               (("offer",), "Your active offer: {offer}.")],
        ask=("Want me to draft a festival post and offer around it?",
             "Kahein toh main iske liye festival post aur offer draft kar dun?")),
    "ipl_match_today": dict(
        cta="binary_yes_no", topic="match-night post", must_source=False,
        facts=[_p("match", "p:match"), _p("venue", "p:venue"), _p("time", "p:match_time_iso", "time"),
               _p("wk", "p:is_weeknight", "wk"), _p("offer", "x:offer")],
        parts=[(("match", "venue", "time"), "{match} at {venue} tonight, {time}."), (("wk",), "It's {wk}."),
               (("offer",), "Your active offer: {offer}.")],
        ask=("Want me to draft a match-night post for you?",
             "Kahein toh main aapke liye match-night post draft kar dun?")),
    "renewal_due": dict(
        cta="binary_yes_no", topic="renewal steps", must_source=False,
        facts=[_p("plan", "p:plan"), _p("days", "p:days_remaining", "n"), _p("amt", "p:renewal_amount", "rs")],
        parts=[(("plan", "days"), "Your {plan} plan has {days} days left."), (("amt",), "Renewal is {amt}.")],
        ask=("Want me to send you the renewal steps?", "Kahein toh main renewal ke steps bhej dun?")),
    "winback_eligible": dict(
        cta="binary_yes_no", topic="win-back plan", must_source=False,
        facts=[_p("days", "p:days_since_expiry", "n"), _p("dip", "p:perf_dip_pct", "pct"),
               _p("lapsed", "p:lapsed_customers_added_since_expiry", "n")],
        parts=[(("days",), "It's been {days} days since your plan expired."),
               (("dip",), "Your performance is down {dip} since then."),
               (("lapsed",), "{lapsed} more customers have lapsed in that time.")],
        ask=("Want me to put together a win-back plan?", "Kahein toh main ek win-back plan bana dun?")),
    "gbp_unverified": dict(
        cta="binary_yes_no", topic="verification", must_source=False,
        facts=[_p("unver", "p:verified", "false"), _p("path", "p:verification_path", "h"),
               _p("uplift", "p:estimated_uplift_pct", "pct")],
        parts=[(("unver",), "Your Google business profile is still unverified."),
               (("uplift",), "Verification is estimated to lift visibility by about {uplift}."),
               (("path",), "Verification route: {path}.")],
        ask=("Want me to start the verification now?", "Kahein toh main verification abhi shuru kar dun?")),
    "curious_ask_due": dict(
        cta="open_ended", topic="post", must_source=False,
        facts=[_p("q", "p:ask_template", "askq")],
        parts=[(("q",), "{q}?")],
        ask=("Just reply with one line and I'll turn it into a Google post you can approve.",
             "Bas ek line bhej dijiye, main usse Google post bana dun jise aap approve kar sakein.")),
    "active_planning_intent": dict(
        cta="binary_yes_no", topic="first draft", must_source=False,
        facts=[_p("topic", "p:intent_topic", "h"), _p("last", "p:merchant_last_message")],
        parts=[(("topic",), "You asked about {topic}."), (("last",), 'You said: "{last}".')],
        ask=("I'll draft a first version for you to edit. Say go and I'll send it here.",
             "Main ek pehla draft bana dunga jise aap edit kar sakein. Go likh dijiye, main yahin bhej dunga.")),
    "category_seasonal": dict(
        cta="binary_yes_no", topic="shelf and promo plan", must_source=False,
        facts=[_p("season", "p:season", "h"), _p("trends", "p:trends", "list")],
        parts=[(("season",), "Seasonal shift for {season}."), (("trends",), "What's moving: {trends}.")],
        ask=("Want me to draft a shelf-and-promo plan around this?",
             "Kahein toh main is par shelf-and-promo plan draft kar dun?")),
    # ---- customer-facing
    "recall_due": dict(
        cta="slot", topic="booking", must_source=False,
        facts=[_p("svc", "p:service_due", "h"), _p("last", "p:last_service_date", "date"),
               _p("due", "p:due_date", "date"), _p("offer", "x:offer")],
        parts=[(("svc", "last"), "It's time for your {svc} (last visit: {last})."),
               (("due",), "Due date: {due}."), (("offer",), "Current offer: {offer}.")],
        ask=_slot_ask),
    "customer_lapsed_hard": dict(
        cta="binary_yes_no", topic="booking", must_source=False,
        facts=[_p("days", "p:days_since_last_visit", "n"), _p("focus", "p:previous_focus", "h"),
               _p("months", "p:previous_membership_months", "n"), _p("offer", "x:offer")],
        parts=[(("days",), "It's been {days} days since your last visit."),
               (("months",), "You were with us for {months} months."),
               (("focus",), "We remember your goal: {focus}."), (("offer",), "Current offer: {offer}.")],
        ask=("Reply YES and we'll reach out to set up a time that suits you.",
             "Haan likh dijiye, hum aapke liye suitable time set up kar denge.")),
    "trial_followup": dict(
        cta="slot", topic="booking", must_source=False,
        facts=[_p("trial", "p:trial_date", "date")],
        parts=[(("trial",), "Thanks for joining the trial session on {trial}.")],
        ask=_slot_ask),
    "wedding_package_followup": dict(
        cta="binary_yes_no", topic="booking", must_source=False,
        facts=[_p("wd", "p:wedding_date", "date"), _p("days", "p:days_to_wedding", "n"),
               _p("window", "p:next_step_window_open", "h")],
        parts=[(("days", "wd"), "{days} days to your wedding on {wd}."),
               (("window",), "Your next step window is open: {window}.")],
        ask=("Reply YES and we'll block a slot for your first session.",
             "Haan likh dijiye, hum aapke pehle session ke liye slot block kar denge.")),
    "chronic_refill_due": dict(
        cta="binary_yes_no", topic="refill", must_source=False,
        facts=[_p("mol", "p:molecule_list", "list"), _p("runs", "p:stock_runs_out_iso", "date"),
               _p("addr", "p:delivery_address_saved", "true"), _p("offer", "x:offer")],
        parts=[(("mol", "runs"), "Your {mol} supply runs out on {runs}."), (("offer",), "Current offer: {offer}."),
               (("addr",), "We can deliver to your saved address.")],
        ask=("Reply YES and we'll prepare your refill.", "Haan likh dijiye, hum aapka refill taiyaar kar denge.")),
}

GENERIC_ASK_MERCHANT = ("Want me to look into it and draft next steps?",
                        "Kahein toh main ise dekh kar next steps draft kar dun?")
GENERIC_ASK_CUSTOMER = ("Reply YES and we'll follow up with the details.",
                        "Haan likh dijiye, hum details ke saath follow up karenge.")


def kind_words(kind: str) -> str:
    return kind.replace("_", " ") or "update"


# ---------------------------------------------------------------- building anchors
def _extract(facts_spec: List[Tuple[str, str, str]], ctx: dict) -> Tuple[Dict[str, str], set]:
    facts: Dict[str, str] = {}
    trig_names: set = set()
    for name, path, fmt in facts_spec:
        scope, _, dotted = path.partition(":")
        base = ctx.get(scope)
        val = get_path(base, dotted) if isinstance(base, dict) else None
        if scope == "x" and not isinstance(val, (int, float, bool, str)):
            val = None
        text = FMT[fmt](val)
        if text:
            facts[name] = text
            if scope in ("p", "d"):
                trig_names.add(name)
    return facts, trig_names


def _render(parts_spec: List[Tuple[Tuple[str, ...], str]], facts: Dict[str, str]):
    parts: List[str] = []
    used: List[str] = []
    for reqs, tmpl in parts_spec:
        ok = all((r[1:] not in facts) if r.startswith("!") else (r in facts) for r in reqs)
        if ok:
            parts.append(tmpl.format_map(facts))
            used.extend(r for r in reqs if not r.startswith("!") and r not in used)
    return parts, used


def _key_tokens(facts: Dict[str, str], used: List[str]) -> Tuple[str, ...]:
    toks = []
    for name in used:
        v = facts.get(name, "")
        if v and len(v) <= 40 and v != "yes" and v not in toks:
            toks.append(v)
    return tuple(toks)


def _make(kind: str, spec: dict, ctx: dict, payload_has_detail: bool) -> Optional[Anchor]:
    facts, trig_names = _extract(spec["facts"], ctx)
    parts, used = _render(spec["parts"], facts)
    if not parts:
        return None
    ask = spec["ask"]
    cta = spec["cta"]
    if callable(ask):
        res = ask(ctx["x"])
        if cta == "slot":
            ask_en, ask_mix, cta = res
        else:
            ask_en, ask_mix = res
    else:
        ask_en, ask_mix = ask
    if cta == "slot":
        cta = "open_ended"
    from_trigger = any(n in trig_names for n in used)
    digest = ctx["d"] or None
    source = facts.get("source") if spec.get("must_source") else None
    return Anchor(
        kind=kind, from_trigger=from_trigger,
        why_now=f"Trigger '{kind}': {parts[0]}",
        facts=tuple(facts.items()), parts=tuple(parts), ask_en=ask_en, ask_mix=ask_mix, cta=cta,
        source=source, key_tokens=_key_tokens(facts, used), topic=spec.get("topic", "plan"),
        slots=tuple(ctx["x"].get("slots") or ()), digest=digest if digest else None)


def _generic(kind: str, ctx: dict, customer_facing: bool) -> Optional[Anchor]:
    facts: Dict[str, str] = {}
    parts: List[str] = []
    for key, val in ctx["p"].items():
        if key in ("placeholder", "metric_or_topic"):
            continue
        text = f_list(val) if isinstance(val, list) else f_s(val)
        if text:
            label = key.replace("_", " ").replace("{", "").replace("}", "")
            facts[label] = text
            parts.append(f"{label}: {text}.")
        if len(parts) >= 5:
            break
    if not parts:
        return None
    ask_en, ask_mix = GENERIC_ASK_CUSTOMER if customer_facing else GENERIC_ASK_MERCHANT
    return Anchor(
        kind=kind, from_trigger=True, why_now=f"Trigger '{kind}': {parts[0]}",
        facts=tuple(facts.items()), parts=tuple([f"Update on {kind_words(kind)}."] + parts),
        ask_en=ask_en, ask_mix=ask_mix, cta="binary_yes_no", source=None,
        key_tokens=tuple(v for v in facts.values() if len(v) <= 40)[:3], topic="plan",
        slots=tuple(ctx["x"].get("slots") or ()))


def _context_anchor(kind: str, ctx: dict, customer_facing: bool) -> Optional[Anchor]:
    """Used only when the trigger payload carries no detail and fallback is allowed
    (offline compose, or LIVE_PLACEHOLDER_FALLBACK=1). Facts come from the merchant /
    customer record; the rationale says so."""
    if customer_facing:
        spec = dict(
            cta="binary_yes_no", topic="booking",
            facts=[_p("last", "c:relationship.last_visit", "date"), _p("visits", "c:relationship.visits_total", "n"),
                   _p("offer", "x:offer")],
            parts=[(("last",), "Your last visit with us was on {last}."), (("visits",), "Your visit count with us: {visits}."),
                   (("offer",), "Current offer: {offer}.")],
            ask=("Reply YES and we'll get in touch to help you book a time.",
                 "Haan likh dijiye, hum aapko time book karne mein madad ke liye sampark karenge."))
    else:
        spec = dict(
            cta="binary_yes_no", topic="plan",
            facts=[_p("ctr", "m:performance.ctr", "pct"), _p("peer", "k:peer_stats.avg_ctr", "pct"),
                   _p("views", "m:performance.views", "n"), _p("calls", "m:performance.calls", "n"),
                   _p("offer", "x:offer"), _p("rating", "k:peer_stats.avg_rating", "n")],
            parts=[(("ctr", "peer"), "Your 30-day CTR is {ctr} against a peer median of {peer}."),
                   (("views", "calls"), "That is {views} views and {calls} calls in the window."),
                   (("offer",), "Your active offer: {offer}.")],
            ask=("Want me to look at your profile and suggest two quick improvements?",
                 "Kahein toh main aapki profile dekh kar do quick improvements suggest kar dun?"))
    a = _make(kind, spec, ctx, False)
    if a is None:
        return None
    return Anchor(
        kind=a.kind, from_trigger=False,
        why_now=f"Trigger '{kind}' arrived without detail; using the {'customer' if customer_facing else 'merchant'} record",
        facts=a.facts, parts=a.parts, ask_en=a.ask_en, ask_mix=a.ask_mix, cta=a.cta, source=None,
        key_tokens=a.key_tokens, topic=a.topic, slots=a.slots)


def select(category: dict, merchant: dict, trigger: dict, customer: Optional[dict],
           allow_context_fallback: bool) -> Optional[Anchor]:
    kind = str(trigger.get("kind") or "")
    payload = trigger.get("payload") if isinstance(trigger.get("payload"), dict) else {}
    placeholder = bool(payload.get("placeholder"))
    digest = resolve_digest(category, payload)
    ctx: Dict[str, Any] = {"p": {} if placeholder else payload, "d": digest or {}, "m": merchant,
                           "c": customer or {}, "k": category}
    ctx["x"] = _build_x(ctx)
    customer_facing = trigger.get("scope") == "customer" and customer is not None
    spec = SPECS.get(kind)
    anchor = _make(kind, spec, ctx, not placeholder) if spec else _generic(kind, ctx, customer_facing)
    if anchor is not None and anchor.from_trigger:
        return anchor
    if not allow_context_fallback:
        return None
    # No trigger-derived fact: use the neutral record-based anchor, never a kind-specific
    # sentence or ask (e.g. "your calls dipped") that the data does not support.
    return _context_anchor(kind, ctx, customer_facing)
