"""Native tool calling over OpenAI-compatible, Anthropic and Gemini APIs, behind one interface.

Messages use one internal shape:
  {"role": "user"|"assistant", "content": str, "tool_calls": [ToolCall]}  and  {"role": "tool", "id": str, "name": str, "content": str}
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from ..config import get_settings
from ..services.providers.llm import _JSONChat


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class ChatResult:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0


class ToolChat(Protocol):
    name: str
    model: str

    def chat(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ChatResult: ...


def _args(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    try:
        out = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {"__invalid_json__": str(raw)[:200]}
    return out if isinstance(out, dict) else {"__invalid_json__": str(raw)[:200]}


class OpenAITools(_JSONChat):
    """OpenAI chat-completions tool calling; also OpenRouter, vLLM and other compatible servers."""

    name = "openai"

    def __init__(self, *a, base_url: str = "https://api.openai.com/v1", reasoning: str = "off", **kw) -> None:
        super().__init__(*a, **kw)
        self.base_url = base_url.rstrip("/")
        self.extra = {"reasoning": {"enabled": False}} if reasoning == "off" and "openrouter.ai" in self.base_url else {}

    def chat(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ChatResult:
        msgs: list[dict[str, Any]] = [{"role": "system", "content": system}]
        for m in messages:
            if m["role"] == "tool":
                msgs.append({"role": "tool", "tool_call_id": m["id"], "content": m["content"]})
            elif m["role"] == "assistant" and m.get("tool_calls"):
                msgs.append({
                    "role": "assistant",
                    "content": m.get("content") or None,
                    "tool_calls": [{"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.arguments, ensure_ascii=False)}} for c in m["tool_calls"]],
                })
            else:
                msgs.append({"role": m["role"], "content": m.get("content", "")})
        payload: dict[str, Any] = {"model": self.model, "temperature": 0, "max_tokens": 900, "messages": msgs, **self.extra}
        if tools:
            payload["tools"] = [{"type": "function", "function": t} for t in tools]
            payload["tool_choice"] = "auto"
        data = self._post(f"{self.base_url}/chat/completions", {"Authorization": f"Bearer {self.api_key}"}, payload)
        msg = data["choices"][0]["message"]
        calls = [ToolCall(c.get("id") or uuid.uuid4().hex[:12], c["function"]["name"], _args(c["function"].get("arguments"))) for c in (msg.get("tool_calls") or [])]
        usage = data.get("usage") or {}
        return ChatResult(msg.get("content") or "", calls, int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0))


class AnthropicTools(_JSONChat):
    name = "anthropic"

    def chat(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ChatResult:
        msgs: list[dict[str, Any]] = []
        for m in messages:
            if m["role"] == "tool":
                block = {"type": "tool_result", "tool_use_id": m["id"], "content": m["content"]}
                if msgs and msgs[-1]["role"] == "user" and isinstance(msgs[-1]["content"], list) and msgs[-1]["content"] and msgs[-1]["content"][0].get("type") == "tool_result":
                    msgs[-1]["content"].append(block)  # results of parallel calls go in one user message
                else:
                    msgs.append({"role": "user", "content": [block]})
            elif m["role"] == "assistant" and m.get("tool_calls"):
                content: list[dict[str, Any]] = [{"type": "text", "text": m["content"]}] if m.get("content") else []
                content += [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments} for c in m["tool_calls"]]
                msgs.append({"role": "assistant", "content": content})
            else:
                msgs.append({"role": m["role"], "content": m.get("content", "")})
        payload: dict[str, Any] = {"model": self.model, "max_tokens": 900, "temperature": 0, "system": system, "messages": msgs}
        if tools:
            payload["tools"] = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tools]
        data = self._post("https://api.anthropic.com/v1/messages", {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}, payload)
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        calls = [ToolCall(b["id"], b["name"], _args(b.get("input"))) for b in data.get("content", []) if b.get("type") == "tool_use"]
        usage = data.get("usage") or {}
        return ChatResult(text, calls, int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0))


class GeminiTools(_JSONChat):
    name = "gemini"

    def chat(self, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]) -> ChatResult:
        contents: list[dict[str, Any]] = []
        for m in messages:
            if m["role"] == "tool":
                part = {"functionResponse": {"name": m["name"], "response": {"result": m["content"]}}}
                if contents and contents[-1]["role"] == "user" and contents[-1]["parts"] and "functionResponse" in contents[-1]["parts"][0]:
                    contents[-1]["parts"].append(part)
                else:
                    contents.append({"role": "user", "parts": [part]})
            elif m["role"] == "assistant":
                parts: list[dict[str, Any]] = [{"text": m["content"]}] if m.get("content") else []
                parts += [{"functionCall": {"name": c.name, "args": c.arguments}} for c in m.get("tool_calls") or []]
                contents.append({"role": "model", "parts": parts or [{"text": ""}]})
            else:
                contents.append({"role": "user", "parts": [{"text": m.get("content", "")}]})
        payload: dict[str, Any] = {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents, "generationConfig": {"temperature": 0, "maxOutputTokens": 900}}
        if tools:
            payload["tools"] = [{"functionDeclarations": tools}]
        data = self._post(f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent", {"x-goog-api-key": self.api_key}, payload)
        parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts)
        calls = [ToolCall(uuid.uuid4().hex[:12], p["functionCall"]["name"], _args(p["functionCall"].get("args"))) for p in parts if "functionCall" in p]
        usage = data.get("usageMetadata") or {}
        return ChatResult(text, calls, int(usage.get("promptTokenCount") or 0), int(usage.get("candidatesTokenCount") or 0))


def build_tool_chats(timeout_s: float, transport: httpx.BaseTransport | None = None) -> list[ToolChat]:
    """The fallback ladder for one turn: primary model, then FALLBACK_MODEL on the same endpoint. Empty without a key."""
    s = get_settings()
    kw: dict[str, Any] = {"timeout_s": timeout_s, "transport": transport}
    p = s.llm_provider
    if p == "openai":
        chats: list[ToolChat] = [OpenAITools(s.openai_api_key, s.openai_model, base_url=s.openai_base_url, reasoning=s.llm_reasoning, **kw)]
        if s.fallback_model and s.fallback_model != s.openai_model:
            chats.append(OpenAITools(s.openai_api_key, s.fallback_model, base_url=s.openai_base_url, reasoning=s.llm_reasoning, **kw))
        return chats
    if p == "anthropic":
        return [AnthropicTools(s.anthropic_api_key, s.anthropic_model, **kw)]
    if p == "gemini":
        return [GeminiTools(s.gemini_api_key, s.gemini_model, **kw)]
    return []
