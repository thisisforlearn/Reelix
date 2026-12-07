"""Local LLM client for a llama.cpp server (OpenAI-compatible or native)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request


class LlmUnavailable(RuntimeError):
    pass


class LlamaCpp:
    def __init__(self, server: str = "http://127.0.0.1:8080", timeout: float = 180.0):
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
                "Start llama.cpp or pass --script."
            ) from exc

    def complete(self, prompt: str, max_tokens: int = 512, temperature: float = 0.7) -> str:
        # native llama.cpp endpoint
        data = self._post(
            "/completion",
            {
                "prompt": prompt,
                "n_predict": max_tokens,
                "temperature": temperature,
                "stop": ["</s>", "<|eot_id|>", "<|im_end|>"],
            },
        )
        return str(data.get("content", "")).strip()

    @staticmethod
    def parse_json(text: str) -> dict:
        start = text.find("{")
        end = text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError(f"LLM did not return JSON: {text[:200]!r}")
        return json.loads(text[start : end + 1])
