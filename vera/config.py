"""Settings. Secrets come only from environment variables."""
import os
from dataclasses import dataclass
from pathlib import Path


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    groq_api_key: str
    model: str
    base_url: str
    llm_timeout: float      # seconds per LLM call
    tick_budget: float      # hard seconds for a whole /v1/tick
    reply_budget: float     # hard seconds for a whole /v1/reply
    max_actions: int
    live_placeholder_fallback: bool   # send even when trigger payload has no detail
    team_name: str
    team_members: str
    contact_email: str


def load_dotenv(path: Path) -> int:
    """Tiny .env reader: KEY=VALUE lines, # comments, optional quotes.
    Never overrides a variable that is already set. Returns how many were loaded."""
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError:
        return 0
    n = 0
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
            v = v[1:-1]
        if k and v and k not in os.environ:
            os.environ[k] = v
            n += 1
    return n


def load_settings() -> Settings:
    if os.environ.get("VERA_DOTENV", "1") != "0":   # tests set VERA_DOTENV=0
        load_dotenv(Path(__file__).resolve().parent.parent / ".env")
        load_dotenv(Path.cwd() / ".env")
    return Settings(
        groq_api_key=os.environ.get("GROQ_API_KEY", ""),
        model=os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile"),
        base_url=os.environ.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
        llm_timeout=_f("LLM_TIMEOUT", 3.5),
        tick_budget=_f("TICK_BUDGET", 8.0),
        reply_budget=_f("REPLY_BUDGET", 8.0),
        max_actions=20,
        live_placeholder_fallback=os.environ.get("LIVE_PLACEHOLDER_FALLBACK", "0") == "1",
        team_name=os.environ.get("TEAM_NAME", "Unnamed team"),
        team_members=os.environ.get("TEAM_MEMBERS", ""),
        contact_email=os.environ.get("CONTACT_EMAIL", ""),
    )
