"""AI call advisor: combines real-time German transcription with user case
background to suggest IVR key presses or German verbal responses.

Uses DashScope's qwen-plus chat model via the OpenAI-compatible HTTP endpoint.
No extra dependencies — re-uses the existing ``aiohttp`` and ``DASHSCOPE_API_KEY``.
"""
from __future__ import annotations

import asyncio
import os
import sys
from typing import Optional

from aiohttp import ClientSession

_MODEL = "qwen-plus"
_API_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
_MAX_HISTORY_PAIRS = 10  # keep last N exchanges (2 messages each)


class Advisor:
    def __init__(self, context: str) -> None:
        self.context = context
        self._session: Optional[ClientSession] = None
        self._lock = asyncio.Lock()  # serialize LLM calls for ordered history
        self._history: list[dict] = []
        self._system_prompt = (
            "你是一个德语电话通话助手。用户是一位在德国的中国人，正在拨打德国方面的电话。\n\n"
            f"用户案例背景：\n{context}\n\n"
            "你的任务：\n"
            "1. 当听到德语自动语音菜单时，根据用户案例推荐应该按哪个键\n"
            "2. 当需要用户口头回答时，建议用户应该说什么（提供德语原文和中文翻译）\n"
            "3. 保持回复简短、直接、可操作\n\n"
            "回复格式：\n"
            "- 菜单选择：直接说明按哪个键，如 \"按 1 — 你的情况属于Schadensmeldung\"\n"
            "- 需要口头回答：提供德语模板，如 \"说: Ich möchte einen Schadensfall melden. (我想报案)\"\n"
            "- 不需要任何操作：回复空"
        )

    async def start(self) -> None:
        self._session = ClientSession()

    async def advise(self, de_text: str) -> Optional[str]:
        """Get advice for a completed German sentence. Thread-safe via lock."""
        async with self._lock:
            self._history.append({"role": "user", "content": f"电话中听到：{de_text}"})
            messages = [{"role": "system", "content": self._system_prompt}] + self._history
            try:
                async with self._session.post(  # type: ignore[union-attr]
                    _API_URL,
                    headers={"Authorization": f"Bearer {os.environ.get('DASHSCOPE_API_KEY', '')}"},
                    json={"model": _MODEL, "messages": messages},
                ) as resp:
                    data = await resp.json()
            except Exception as e:
                print(f"[advisor] API error: {e}", file=sys.stderr)
                self._history.pop()
                return None
            try:
                advice = data["choices"][0]["message"]["content"]
            except (KeyError, IndexError):
                print(f"[advisor] unexpected response: {data}", file=sys.stderr)
                self._history.pop()
                return None
            if not advice or not advice.strip():
                self._history.pop()
                return None
            self._history.append({"role": "assistant", "content": advice})
            # Trim history to bound context size.
            if len(self._history) > _MAX_HISTORY_PAIRS * 2:
                self._history = self._history[-_MAX_HISTORY_PAIRS * 2:]
            return advice.strip()

    async def stop(self) -> None:
        if self._session:
            await self._session.close()
            self._session = None
