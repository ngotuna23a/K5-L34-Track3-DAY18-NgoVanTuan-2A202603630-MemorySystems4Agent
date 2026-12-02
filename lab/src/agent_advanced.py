from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from config import LabConfig, load_config
from memory_store import (
    CompactMemoryManager, UserProfileStore, estimate_tokens, extract_profile_updates,
    merge_facts, profile_facts, profile_response, thread_key,
)


@dataclass
class AgentContext:
    user_id: str
    memory_path: str


class AdvancedAgent:
    """Offline agent combining recent messages, compact summary and User.md."""

    def __init__(self, config: LabConfig | None = None, force_offline: bool = False) -> None:
        self.config = config or load_config()
        self.force_offline = force_offline
        self.profile_store = UserProfileStore(self.config.state_dir / "profiles")
        self.compact_memory = CompactMemoryManager(
            threshold_tokens=self.config.compact_threshold_tokens,
            keep_messages=self.config.compact_keep_messages,
        )
        self.thread_tokens: dict[str, int] = {}
        self.thread_prompt_tokens: dict[str, int] = {}
        self._thread_keys: dict[str, set[str]] = {}
        # Live mode is optional; this implementation always stays offline.
        self.langchain_agent = None

    def reply(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        key = thread_key(user_id, thread_id)
        self._thread_keys.setdefault(thread_id, set()).add(key)
        return self._reply_offline(user_id, key, message)

    def token_usage(self, thread_id: str) -> int:
        return sum(self.thread_tokens.get(key, 0) for key in self._thread_keys.get(thread_id, ()))

    def prompt_token_usage(self, thread_id: str) -> int:
        return sum(self.thread_prompt_tokens.get(key, 0) for key in self._thread_keys.get(thread_id, ()))

    def memory_file_size(self, user_id: str) -> int:
        return self.profile_store.file_size(user_id)

    def compaction_count(self, thread_id: str) -> int:
        return sum(self.compact_memory.compaction_count(key) for key in self._thread_keys.get(thread_id, ()))

    def _reply_offline(self, user_id: str, thread_id: str, message: str) -> dict[str, Any]:
        """Persist corrections before constructing the context for this turn."""
        self.profile_store.update_facts(user_id, extract_profile_updates(message))
        self.compact_memory.append(thread_id, "user", message)
        prompt_tokens = self._estimate_prompt_context_tokens(user_id, thread_id)
        answer = self._offline_response(user_id, thread_id, message)
        self.compact_memory.append(thread_id, "assistant", answer)
        self.thread_tokens[thread_id] = self.thread_tokens.get(thread_id, 0) + estimate_tokens(message) + estimate_tokens(answer)
        self.thread_prompt_tokens[thread_id] = self.thread_prompt_tokens.get(thread_id, 0) + prompt_tokens
        return {"response": answer, "prompt_tokens": prompt_tokens, "mode": "offline"}

    def _estimate_prompt_context_tokens(self, user_id: str, thread_id: str) -> int:
        """Measure content components once; current user is already in recent."""
        context = self.compact_memory.context(thread_id)
        return (estimate_tokens(self.profile_store.read_text(user_id))
                + estimate_tokens(context["summary"])
                + sum(estimate_tokens(item["content"]) for item in context["messages"]))

    def _offline_response(self, user_id: str, thread_id: str, message: str) -> str:
        """Profile is authoritative when an older summary contains stale facts."""
        context = self.compact_memory.context(thread_id)
        facts = profile_facts(context["summary"])
        for item in context["messages"]:
            if item["role"] == "user":
                facts = merge_facts(facts, extract_profile_updates(item["content"]))
        facts.update(self.profile_store.facts(user_id))
        return profile_response(facts, message)

    def _maybe_build_langchain_agent(self):
        """TUỲ CHỌN (bonus live mode) — bỏ qua được nếu chỉ làm offline.

        Wire a live agent with tools and compact middleware.

        High-level design:
        - `build_chat_model(self.config.model)` for the selected provider
        - `InMemorySaver` for short-term thread state
        - tool to read `User.md`
        - tool to write/edit `User.md`
        - dynamic prompt that injects profile memory
        - summarization middleware for long threads
        """

        return None
