# -*- coding: utf-8 -*-
"""
对话记忆：按会话维护滑动窗口上下文，供 DeepSeek 参考。
支持对特定会话单独覆盖记忆条数（如对某联系人设更长上下文）。
"""
from collections import defaultdict


class ChatMemory:
    def __init__(self, max_history: int = 12):
        self.max_history = max_history
        self._store = defaultdict(list)

    def add(self, chat: str, role: str, content: str, max_history: int = None) -> None:
        """追加一条上下文。role: system/user/assistant。
        max_history：可选，覆盖默认条数（用于按联系人差异化）。
        """
        limit = max_history or self.max_history
        self._store[chat].append({"role": role, "content": content})
        if len(self._store[chat]) > limit:
            del self._store[chat][: len(self._store[chat]) - limit]

    def get(self, chat: str) -> list:
        """返回某会话的上下文列表（openai messages 格式）。"""
        return list(self._store.get(chat, []))

    def reset(self, chat: str = None) -> None:
        if chat is None:
            self._store.clear()
        else:
            self._store.pop(chat, None)

    def sizes(self) -> dict:
        return {k: len(v) for k, v in self._store.items()}

    def chat_count(self) -> int:
        return len(self._store)
