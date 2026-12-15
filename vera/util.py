"""Small helpers: number/date parsing and text normalisation."""
import re
from datetime import datetime, timezone
from typing import Any, Optional

NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def norm_num(token: str) -> str:
    """'1,499' -> '1499', '05' -> '5', '2.10' -> '2.1'."""
    t = token.replace(",", "").rstrip(".")
    try:
        f = float(t)
    except ValueError:
        return t
    if f == int(f):
        return str(int(f))
    return ("%f" % f).rstrip("0").rstrip(".")


def numbers_in(text: str) -> set:
    return {norm_num(m) for m in NUM_RE.findall(text)}


def parse_dt(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d


def norm_text(s: str) -> str:
    """Lowercase, drop punctuation, collapse spaces (for repeat detection)."""
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", s.lower())).strip()


def squash(s: str) -> str:
    """Alphanumerics only, lowercase (for 'source appears in body' checks)."""
    return re.sub(r"[^a-z0-9]", "", s.lower())


def get_path(obj: Any, path: str) -> Any:
    cur = obj
    for p in path.split("."):
        if isinstance(cur, dict) and p in cur:
            cur = cur[p]
        else:
            return None
    return cur
