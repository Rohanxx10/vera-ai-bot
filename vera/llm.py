"""Groq chat client (OpenAI-compatible endpoint). Key and model come from env vars."""
import json
import re
from typing import Optional

import httpx


class LLMError(Exception):
    pass


def parse_json_object(text: str) -> dict:
    try:
        obj = json.loads(text)
    except (ValueError, TypeError):
        m = re.search(r"\{.*\}", text or "", re.S)
        if not m:
            raise LLMError("no JSON object in reply")
        try:
            obj = json.loads(m.group(0))
        except ValueError as e:
            raise LLMError(f"bad JSON: {e}")
    if not isinstance(obj, dict):
        raise LLMError("JSON reply is not an object")
    return obj


class LLMClient:
    def __init__(self, api_key: str, model: str, base_url: str, timeout: float,
                 transport: Optional[httpx.AsyncBaseTransport] = None) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.transport = transport

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    async def chat_json(self, system: str, user: str, timeout: Optional[float] = None) -> dict:
        t = timeout or self.timeout
        body = {
            "model": self.model, "temperature": 0, "max_tokens": 500,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {"type": "json_object"},
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        try:
            async with httpx.AsyncClient(timeout=t, transport=self.transport) as client:
                resp = await client.post(f"{self.base_url}/chat/completions", json=body, headers=headers)
                if resp.status_code == 400 and "response_format" in resp.text:
                    body.pop("response_format")
                    resp = await client.post(f"{self.base_url}/chat/completions", json=body, headers=headers)
        except httpx.HTTPError as e:
            raise LLMError(f"http error: {type(e).__name__}")
        if resp.status_code != 200:
            raise LLMError(f"status {resp.status_code}")
        try:
            content = resp.json()["choices"][0]["message"]["content"]
        except (KeyError, IndexError, ValueError, TypeError):
            raise LLMError("unexpected response shape")
        return parse_json_object(content)
