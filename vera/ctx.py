"""Helpers that read recipient facts out of the contexts."""
import re
from typing import List, Optional

HI_MARKERS = {
    "hai", "hain", "aap", "aapka", "aapke", "aapki", "apke", "apka", "apki", "kya", "kar",
    "karein", "karun", "dun", "kahein", "chahiye", "chahein", "chahte", "bataiye", "batayein",
    "bata", "batao", "dijiye", "liye", "nahi", "haan", "namaste", "shukriya", "abhi", "mein",
    "mujhe", "kijiye", "toh", "hamare", "humein", "ya", "aur", "ke", "ka", "ki", "sawaal",
    "hafte", "taiyaar", "likh", "dhanyavad", "bilkul", "theek", "zaroor", "chalo",
}
DEVANAGARI = re.compile(r"[\u0900-\u097F]")


def hindi_marker_count(text: str) -> int:
    if DEVANAGARI.search(text):
        return 99
    return sum(1 for w in re.findall(r"[a-zA-Z]+", text.lower()) if w in HI_MARKERS)


def merchant_name(merchant: dict) -> str:
    return (merchant.get("identity") or {}).get("name") or "your business"


def salutation(category: dict, merchant: dict) -> str:
    ident = merchant.get("identity") or {}
    owner = ident.get("owner_first_name") or ""
    examples = (category.get("voice") or {}).get("salutation_examples") or []
    if owner:
        if owner.startswith("Dr"):
            return owner
        if any(isinstance(e, str) and e.startswith("Dr") for e in examples):
            return "Dr. " + owner
        return owner
    return ident.get("name") or "there"


def customer_name(customer: Optional[dict]) -> str:
    if not customer:
        return "there"
    return (customer.get("identity") or {}).get("name") or "there"


def active_offers(merchant: dict) -> List[str]:
    out = []
    for o in merchant.get("offers") or []:
        if isinstance(o, dict) and o.get("status") == "active" and o.get("title"):
            out.append(str(o["title"]))
    return out


def target_lang(merchant: dict, customer: Optional[dict]) -> str:
    """'en' or 'mix' (Hindi-English). Other regional mixes are written in English
    because this bot has no validated way to write them."""
    if customer:
        pref = str(((customer.get("identity") or {}).get("language_pref")) or "en").lower()
        return "mix" if pref.startswith("hi") else "en"
    langs = [str(x).lower() for x in ((merchant.get("identity") or {}).get("languages") or [])]
    return "mix" if "hi" in langs else "en"


def taboo_phrases(category: dict) -> List[str]:
    voice = category.get("voice") or {}
    raw = voice.get("vocab_taboo") or voice.get("taboos") or []
    out = []
    for t in raw:
        if isinstance(t, str):
            cleaned = re.sub(r"\(.*?\)", "", t).strip().lower()
            if cleaned:
                out.append(cleaned)
    return out
