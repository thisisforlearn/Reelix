"""Local LLM client for a llama.cpp server (OpenAI-compatible or native)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request


class LlmUnavailable(RuntimeError):
    pass


class LlamaCpp:
    def __init__(self, server: str = "http://127.0.0.1:8080", timeout: float = 600.0):
        self.server = server.rstrip("/")
        self.timeout = timeout

    def _post(self, path: str, payload: dict) -> dict:
        req = urllib.request.Request(
            self.server + path,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, ConnectionError, TimeoutError) as exc:
            raise LlmUnavailable(
                f"local LLM server not reachable at {self.server} ({exc}). "
                "Start it with `reelix llm` (or pass --script)."
            ) from exc

    def complete(self, prompt: str, max_tokens: int = 512, temperature: float = 0.7) -> str:
        # OpenAI-compatible chat endpoint: applies the model's chat template.
        data = self._post(
            "/v1/chat/completions",
            {
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
        )
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        text = str(message.get("content") or "").strip()
        if not text:
            # reasoning models can spend the whole budget in reasoning_content
            text = str(message.get("reasoning_content") or "").strip()
        return text

    @staticmethod
    def parse_json(text: str) -> dict:
        text = text.strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
        # reasoning models may emit prose with braces before the real answer:
        # scan balanced objects and prefer the last valid one.
        for start in [i for i, c in enumerate(text) if c == "{"][::-1]:
            depth = 0
            for end in range(start, len(text)):
                if text[end] == "{":
                    depth += 1
                elif text[end] == "}":
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(text[start : end + 1])
                        except json.JSONDecodeError:
                            break
        raise ValueError(f"LLM did not return JSON: {text[:200]!r}")
