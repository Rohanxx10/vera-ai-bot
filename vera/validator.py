"""Deterministic message validator. The LLM cannot override it."""
import re
from dataclasses import dataclass, field
from typing import List, Set

from .ctx import DEVANAGARI, hindi_marker_count
from .util import norm_text, numbers_in, squash

URL_RE = re.compile(r"(https?://|www\.|\b[a-z0-9-]+\.(com|in|co|org|net|io|app)\b)", re.I)
REINTRO_RE = re.compile(r"\b(i['\u2019]?m|i am|this is|it['\u2019]s|main)\s+vera\b|\bvera\s+(here|speaking)\b", re.I)
GUILT_URGENCY_RE = re.compile(
    r"\b(hurry|last chance|act now|only today|don'?t miss out|limited time|running out of time|"
    r"you (missed|neglected|abandoned|ignored)|you should have|why haven'?t you)\b", re.I)
CUSTOMER_BAD_RE = re.compile(
    r"\b(overweight|obese|ugly|unhealthy|diabetic|hypertensive|afford|broke|lazy|out of shape)\b", re.I)
CTA_WORDS_RE = re.compile(
    r"\b(reply|say go|let me know|let us know|tell us|tell me|likh dijiye|bata dijiye|bhej dijiye)\b", re.I)

ALLOWED_CAPS = {
    "vera", "whatsapp", "google", "gbp", "ctr", "yes", "stop", "confirm", "reply", "hi", "hello", "hey",
    "namaste", "dr", "ok", "okay", "sir", "madam", "ji", "magicpin", "go", "cde", "dci", "ida",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "mon", "tue", "wed", "thu", "fri", "sat", "sun",
    "january", "february", "march", "april", "may", "june", "july", "august", "september",
    "october", "november", "december", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep",
    "oct", "nov", "dec", "rx", "sms", "upi", "qr", "faq",
}


@dataclass
class ValCtx:
    allowed_numbers: Set[str]
    vocab: Set[str]
    taboos: List[str]
    lang: str                      # 'en' | 'mix'
    cta: str                       # open_ended | binary_yes_no | multi_choice_slot | none ...
    is_first: bool
    prev_norms: Set[str]
    customer_facing: bool
    must_include: List[str] = field(default_factory=list)   # squashed strings that must appear
    key_tokens: List[str] = field(default_factory=list)     # at least one must appear
    check_cta: bool = True


def unknown_names(body: str, vocab: Set[str]) -> List[str]:
    bad: List[str] = []
    for sent in re.split(r"(?<=[.!?:\n])\s+", body):
        toks = re.findall(r"[A-Za-z][A-Za-z'\u2019]*", sent)
        for i, t in enumerate(toks):
            if i == 0:
                continue
            base = re.sub(r"['\u2019]s$", "", t)
            if len(base) < 3 or not base[0].isupper():
                continue
            low = base.lower()
            if low in vocab or low in ALLOWED_CAPS:
                continue
            bad.append(base)
    return bad


def validate(body: str, v: ValCtx) -> List[str]:
    errs: List[str] = []
    if not isinstance(body, str) or not body.strip():
        return ["empty body"]
    text = body.strip()
    if len(text) > 900:
        errs.append("too long")
    if URL_RE.search(text):
        errs.append("contains URL")

    allowed = set(v.allowed_numbers)
    if v.cta == "multi_choice_slot":
        allowed |= {"1", "2", "3"}
    for n in sorted(numbers_in(text)):
        if n not in allowed:
            errs.append(f"number not in context: {n}")

    bad_names = unknown_names(text, v.vocab)
    if bad_names:
        errs.append("name/word not in context: " + ", ".join(sorted(set(bad_names))[:5]))

    low = text.lower()
    for t in v.taboos:
        if t and t in low:
            errs.append(f"taboo word: {t}")

    if v.lang == "en":
        if DEVANAGARI.search(text) or hindi_marker_count(text) >= 2:
            errs.append("language: expected English")
    elif hindi_marker_count(text) < 1:
        errs.append("language: expected Hindi-English mix")

    if v.check_cta:
        sentences = [s for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
        last = sentences[-1] if sentences else text
        q = text.count("?")
        if v.cta == "none":
            if q or CTA_WORDS_RE.search(text):
                errs.append("CTA present but cta=none")
        elif v.cta == "any":
            if q > 1:
                errs.append("more than one question")
        else:
            if q > 1:
                errs.append("more than one question")
            if "?" not in last and not CTA_WORDS_RE.search(last):
                errs.append("CTA is not the last sentence")

    if norm_text(text) in v.prev_norms:
        errs.append("repeat of an earlier message")
    if not v.is_first and REINTRO_RE.search(text):
        errs.append("re-introduction after first message")
    if GUILT_URGENCY_RE.search(text):
        errs.append("guilt or false-urgency wording")
    if v.customer_facing:
        if "vera" in low:
            errs.append("customer-facing message mentions Vera")
        if CUSTOMER_BAD_RE.search(text):
            errs.append("assumption about the customer's health, appearance or money")

    sq = squash(text)
    for m in v.must_include:
        if m and m not in sq:
            errs.append("missing required source/citation")
            break
    if v.key_tokens and not any(squash(k) in sq for k in v.key_tokens if squash(k)):
        errs.append("anchor fact not used in body")
    return errs
