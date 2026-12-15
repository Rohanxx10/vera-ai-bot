"""Process-wide in-memory state (single worker, no database)."""
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Dict, List, Optional, Set

from .composer import Deps
from .config import Settings
from .llm import LLMClient
from .store import ContextStore


@dataclass
class ConvState:
    conversation_id: str
    merchant_id: str
    customer_id: Optional[str]
    send_as: str
    topic: str = "plan"
    summary: str = ""
    facts: Dict[str, str] = field(default_factory=dict)
    slots: List[str] = field(default_factory=list)
    bot_bodies: List[str] = field(default_factory=list)
    merchant_msgs: List[str] = field(default_factory=list)
    auto_count: int = 0
    stalls: int = 0
    closed: bool = False


class AppState:
    def __init__(self, settings: Settings, llm: Optional[LLMClient] = None) -> None:
        self.settings = settings
        self.started = time.time()
        self.llm = llm or LLMClient(settings.groq_api_key, settings.model, settings.base_url, settings.llm_timeout)
        self.reset()

    def reset(self) -> None:
        self.store = ContextStore()
        self.conversations: Dict[str, ConvState] = {}
        self.used_keys: Set[str] = set()
        self.opted_out_merchants: Set[str] = set()
        self.opted_out_customers: Set[str] = set()
        self.sent_bodies: Dict[str, List[str]] = {}
        self.merchant_auto_streak: Dict[str, int] = {}
        self.cache: Dict[str, str] = {}
        self.skip_log: Deque[str] = deque(maxlen=300)

    @property
    def deps(self) -> Deps:
        return Deps(llm=self.llm, cache=self.cache)
