"""Reply handling: rules first; the LLM is used only for open questions."""
import asyncio
import json
import re
import time
from typing import Any, Dict, Optional

from .composer import Deps
from .ctx import hindi_marker_count, taboo_phrases
from .llm import LLMError
from .state import AppState, ConvState
from .util import norm_text, numbers_in
from .validator import ValCtx, validate

OPT_OUT = re.compile(
    r"(^\s*stop\s*[.!]*\s*$)|\b(stop|quit|unsubscribe)\b.*\b(messag|send|text|contact|call|bother|whatsapp|msg)"
    r"|\bdon'?t (message|text|contact|send|bother|call)|\bdo not (message|text|contact|send|bother|call)"
    r"|\bleave me alone\b|\bspam\b|\buseless\b|\bbother(ing)? me\b|\bharass|\bstop (it|this)\b"
    r"|\bremove (me|my number)\b|\bblock(ed|ing)?\b|\b(idiot|stupid|nonsense|rubbish|shut up|bullshit|scam|fuck\w*)\b"
    r"|\b(mat|na)\s+(bhejo|bhejna|karo)\b|\bband\s+kar|\bpareshan|\bmessage\s+(mat|band)", re.I)
NOT_INTERESTED = re.compile(
    r"\bnot interested\b|\bno (thanks|thank you|need)\b|^\s*(no|nope|nah|nahi|nahin)\s*[.!]*\s*$"
    r"|\bnahi chahiye\b|\bdon'?t need\b|\bnot required\b|\bnot looking\b", re.I)
AUTO_REPLY = re.compile(
    r"thank(s| you) for contacting|our team will (respond|get back|revert|reach)|we will get back to you"
    r"|automated (assistant|reply|response|message)|auto[- ]?reply|currently unavailable|out of office"
    r"|aapki jaankari ke liye|hum jald hi|main ek automated|business hours|will respond (shortly|soon)", re.I)
ASK_TIME = re.compile(
    r"\b(later|busy|tomorrow|tmrw|next week|in a meeting|call me|give me (some )?time|remind me|baad mein|"
    r"baad me|abhi nahi|kal|thodi der|not now)\b", re.I)
STRONG_INTENT = re.compile(
    r"let'?s do it|lets do it|go ahead|sounds good|please (do|proceed|send|start)|do it|sign me up"
    r"|what'?s next|whats next|kar do|karo|bhej do|bilkul|i want to join|judna|judrna|join karna|chalo", re.I)
YES_START = re.compile(r"^\s*(yes|yeah|yep|yup|haan|han|ha|ok|okay|sure|done|go|proceed)\b", re.I)
INTERROGATIVE = re.compile(r"\?|\b(how|why|what|which|price|cost|kitna|kyun|kaise|kab|kya)\b", re.I)
OFF_TOPIC = re.compile(
    r"\b(gst|itr|income tax|tax return|tds|accounting|accountant|audit|loan|insurance|visa|passport|lawyer|"
    r"legal notice|court|salary|payroll|recipe|joke|cricket score|weather|stock market|crypto|politic\w*|election)\b", re.I)
TAX_LIKE = re.compile(r"\b(gst|itr|income tax|tax return|tds|accounting|accountant|audit)\b", re.I)
DAY_WORDS = re.compile(r"\b(tomorrow|tmrw|kal|next week)\b", re.I)

T = {
    "apology": ("Sorry for the interruption, and apologies for the trouble. I won't message you again. Have a good day.",
                "Maaf kijiye, pareshani ke liye sorry. Hum aapko aur message nahi karenge. Aapka din shubh ho."),
    "auto_retry": ("Looks like an automated reply. When the owner sees this, a quick YES will get this started.",
                   "Lagta hai yeh automated reply hai. Jab owner dekhein, bas YES likh dijiye, kaam shuru ho jayega."),
    "intent_m": ("Great, going ahead now. I'm preparing the {topic} and will send it here shortly. Next, I'll ask you to confirm before anything goes out.",
                 "Badhiya, abhi shuru karte hain. {topic} taiyaar ho raha hai aur yahin bhej diya jayega. Next step: kuch bhi bhejne se pehle aapka confirm zaroori hai."),
    "intent_c": ("Thank you, noted. We're arranging your {topic} now and will confirm here shortly.",
                 "Shukriya, note kar liya. Aapka {topic} arrange ho raha hai, hum yahin confirm karenge."),
    "slot_ok": ("Done, we've noted {slot} for you. We'll confirm here shortly.",
                "Done, {slot} aapke liye note kar liya hai. Hum yahin confirm karenge."),
    "off_m": ("Sorry, that is outside what I can help with here{ca}. Back to what we were doing: want me to go ahead with the {topic}?",
              "Sorry, yeh meri help ke bahar hai{ca}. Wapas apne kaam par: kahein toh main {topic} aage badha dun?"),
    "off_c": ("Sorry, that is outside what we can help with here{ca}. Back to your {topic}: shall we go ahead?",
              "Sorry, yeh hamare bas ke bahar hai{ca}. Wapas aapke {topic} par: kya hum aage badhein?"),
    "open_fb": ("Good question, and I don't want to guess. {facts}I'll check and come back here with a precise answer. Meanwhile, want me to go ahead with the {topic}?",
                "Achha sawaal hai, main andaza nahi lagana chahta. {facts}Main check karke yahin jawab dunga. Tab tak, kahein toh {topic} aage badha dun?"),
}
CA_EN, CA_MIX = " (your CA or advisor is the right person for it)", " (iske liye aapka CA ya advisor sahi rahenge)"

REPLY_SYSTEM = """You reply on WhatsApp for a merchant-growth assistant. Rules, all mandatory:
1. Answer the MESSAGE briefly (max 3 sentences) using ONLY facts in FACTS and CONTEXT. If you do not have the answer, say you will check and come back; never guess numbers, prices, names or dates.
2. Reply in LANGUAGE (match the person's message). No URLs. No emojis. Do not re-introduce yourself.
3. End with at most one short next-step question tied to TOPIC.
Return JSON only: {"body": "<reply>"}"""


def detect_lang(msg: str) -> str:
    return "mix" if hindi_marker_count(msg) >= 1 else "en"


def _pick(key: str, lang: str, **kw: str) -> str:
    en, mix = T[key]
    return (mix if lang == "mix" else en).format(**kw)


def _send(state: AppState, conv: ConvState, body: str, cta: str, rationale: str) -> dict:
    n = norm_text(body)
    if not body.strip() or n in {norm_text(b) for b in conv.bot_bodies}:
        conv.stalls += 1
        if conv.stalls >= 2:
            return _end(conv, "Nothing new to add without repeating myself; closing the conversation politely.")
        return {"action": "wait", "wait_seconds": 1800,
                "rationale": "Would repeat an earlier message, so waiting instead."}
    conv.stalls = 0
    conv.bot_bodies.append(body)
    state.sent_bodies.setdefault(conv.merchant_id, []).append(body)
    return {"action": "send", "body": body, "cta": cta, "rationale": rationale}


def _end(conv: ConvState, rationale: str) -> dict:
    conv.closed = True
    return {"action": "end", "rationale": rationale}


async def _open_question(state: AppState, conv: ConvState, msg: str, lang: str, customer_facing: bool,
                         deadline: float) -> Optional[str]:
    merchant = state.store.get("merchant", conv.merchant_id) or {}
    category = state.store.get("category", merchant.get("category_slug", "")) or {}
    brief = {"business": (merchant.get("identity") or {}).get("name"),
             "performance_30d": merchant.get("performance"), "active_offers": [
                 o.get("title") for o in merchant.get("offers") or [] if isinstance(o, dict) and o.get("status") == "active"],
             "peer_stats": category.get("peer_stats")}
    allowed_text = json.dumps([brief, conv.facts, conv.summary], ensure_ascii=False, default=str)
    vocab = set(re.findall(r"[a-z]+", (allowed_text + " " + json.dumps(category.get("voice") or {})).lower()))
    vctx = ValCtx(allowed_numbers=numbers_in(allowed_text), vocab=vocab, taboos=taboo_phrases(category),
                  lang=lang, cta="any", is_first=False, prev_norms={norm_text(b) for b in conv.bot_bodies},
                  customer_facing=customer_facing)
    if state.llm.enabled:
        prompt = json.dumps({"MESSAGE": msg, "LANGUAGE": "Hindi-English mix, Roman script" if lang == "mix" else "English",
                             "TOPIC": conv.topic, "FACTS": conv.facts, "CONTEXT": brief,
                             "LAST_BOT_MESSAGE": conv.bot_bodies[-1] if conv.bot_bodies else ""},
                            ensure_ascii=False, default=str)
        errors: list = []
        for _ in (1, 2):
            remaining = deadline - time.monotonic()
            if remaining < 0.4:
                break
            p = prompt if not errors else prompt[:-1] + ', "PREVIOUS_ATTEMPT_REJECTED_FOR": ' + json.dumps(errors) + "}"
            try:
                out = await asyncio.wait_for(
                    state.llm.chat_json(REPLY_SYSTEM, p, timeout=min(state.llm.timeout, remaining)),
                    timeout=min(state.llm.timeout, remaining) + 0.2)
            except (LLMError, asyncio.TimeoutError):
                errors = ["llm call failed"]
                continue
            cand = out.get("body")
            if isinstance(cand, str) and cand.strip():
                errs = validate(cand.strip(), vctx)
                if not errs:
                    return cand.strip()
                errors = errs
    facts = f"Here's what I can confirm from your data: {conv.summary} " if conv.summary else ""
    if lang == "mix" and conv.summary:
        facts = f"Aapke data se main yeh confirm kar sakta hoon: {conv.summary} "
    return _pick("open_fb", lang, facts=facts, topic=conv.topic)


async def handle_reply(state: AppState, req: Dict[str, Any], deadline: float) -> dict:
    cid = str(req.get("conversation_id") or "")
    mid = str(req.get("merchant_id") or "")
    cust = req.get("customer_id") if isinstance(req.get("customer_id"), str) else None
    role = str(req.get("from_role") or "merchant")
    msg = str(req.get("message") or "").strip()

    conv = state.conversations.get(cid)
    if conv is None:
        conv = ConvState(conversation_id=cid, merchant_id=mid, customer_id=cust,
                         send_as="merchant_on_behalf" if role == "customer" else "vera")
        state.conversations[cid] = conv
    customer_facing = role == "customer" or conv.send_as == "merchant_on_behalf"
    lang = detect_lang(msg)

    if conv.closed or conv.merchant_id in state.opted_out_merchants and not customer_facing:
        return {"action": "end", "rationale": "Conversation already closed or opted out."}
    if conv.customer_id and conv.customer_id in state.opted_out_customers:
        return {"action": "end", "rationale": "Customer opted out earlier."}
    if not msg:
        return {"action": "wait", "wait_seconds": 1800, "rationale": "Empty message; waiting."}
    if len(conv.bot_bodies) >= 8:
        return _end(conv, "Enough turns in this conversation; closing politely.")

    prior_norms = {norm_text(m) for m in conv.merchant_msgs}
    conv.merchant_msgs.append(msg)

    # 1. opt-out / hostile
    if OPT_OUT.search(msg):
        if customer_facing and conv.customer_id:
            state.opted_out_customers.add(conv.customer_id)
        elif not customer_facing:
            state.opted_out_merchants.add(conv.merchant_id)
        body = _pick("apology", lang)
        conv.bot_bodies.append(body)
        state.sent_bodies.setdefault(conv.merchant_id, []).append(body)
        conv.closed = True
        return {"action": "send", "body": body, "cta": "none",
                "rationale": "Opt-out or hostile message: apologised once and closed; no further sends."}

    # 2. not interested
    if NOT_INTERESTED.search(msg) and not ASK_TIME.search(msg):
        return _end(conv, "Clear 'not interested'; ending politely without further asks.")

    # 3. auto-reply (canned or repeated text)
    nm = norm_text(msg)
    repeated = len(nm) >= 25 and nm in prior_norms
    if AUTO_REPLY.search(msg) or repeated:
        conv.auto_count += 1
        streak = state.merchant_auto_streak.get(conv.merchant_id, 0) + 1
        state.merchant_auto_streak[conv.merchant_id] = streak
        if max(conv.auto_count, streak) >= 2:
            return _end(conv, "Same automated reply again; ending instead of nudging a bot.")
        return _send(state, conv, _pick("auto_retry", lang), "binary_yes_no",
                     "Looks like an auto-reply; one short retry aimed at the human owner.")
    state.merchant_auto_streak[conv.merchant_id] = 0
    conv.auto_count = 0

    # 4. customer picking a slot by number
    m = re.fullmatch(r"\s*([1-3])\s*[.!]?\s*", msg)
    if m and conv.slots and int(m.group(1)) <= len(conv.slots):
        slot = conv.slots[int(m.group(1)) - 1]
        return _send(state, conv, _pick("slot_ok", lang, slot=slot), "none", f"Customer chose option {m.group(1)}: {slot}.")

    # 5. asks for time
    if ASK_TIME.search(msg):
        return {"action": "wait", "wait_seconds": 86400 if DAY_WORDS.search(msg) else 1800,
                "rationale": "They asked for time; waiting instead of pushing."}

    # 6. clear intent -> act now
    if STRONG_INTENT.search(msg) or (YES_START.search(msg) and not INTERROGATIVE.search(msg)):
        key = "intent_c" if customer_facing else "intent_m"
        return _send(state, conv, _pick(key, lang, topic=conv.topic), "none",
                     "Clear yes: confirming the action and what happens next, with no new qualifying question.")

    # 7. off-topic
    if OFF_TOPIC.search(msg):
        ca = (CA_MIX if lang == "mix" else CA_EN) if TAX_LIKE.search(msg) else ""
        key = "off_c" if customer_facing else "off_m"
        return _send(state, conv, _pick(key, lang, ca=ca, topic=conv.topic), "binary_yes_no",
                     "Off-topic request: one polite line, then back to the original topic.")

    # 8. open question -> LLM (validated) or deterministic fallback
    body = await _open_question(state, conv, msg, lang, customer_facing, deadline)
    return _send(state, conv, body, "open_ended", "Open question answered only from supplied facts; asks one next step.")
