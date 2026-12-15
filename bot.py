"""Entry point.
  uvicorn bot:app --host 0.0.0.0 --port 8080 --workers 1     (live bot, 5 endpoints)
  from bot import compose                                    (documented offline contract)
"""
from vera.api import app          # noqa: F401
from vera.composer import compose  # noqa: F401

__all__ = ["app", "compose"]
