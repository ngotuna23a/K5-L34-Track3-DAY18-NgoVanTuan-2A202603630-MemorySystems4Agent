from __future__ import annotations

from pathlib import Path
from dataclasses import replace

import pytest

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config
from memory_store import UserProfileStore, estimate_tokens, thread_key


def make_config(tmp_path: Path):
    """Each test owns its profile directory and a low compact threshold."""
    return replace(load_config(tmp_path), state_dir=tmp_path / "state",
                   compact_threshold_tokens=90, compact_keep_messages=2)


def test_user_markdown_read_write_edit(tmp_path: Path) -> None:
    store = UserProfileStore(make_config(tmp_path).state_dir / "profiles")
    assert store.read_text("learner") == ""
    path = store.write_text("learner", "Nơi ở: Vinh. Vinh là nơi cũ.")
    assert path.name == "User.md"
    assert store.edit_text("learner", "Vinh", "Hội An") is True
    expected = "Nơi ở: Hội An. Vinh là nơi cũ."
    assert UserProfileStore(store.root_dir).read_text("learner") == expected
    assert store.file_size("learner") == len(expected.encode("utf-8"))
    assert store.edit_text("learner", "không tồn tại", "x") is False
    assert store.read_text("another") == ""


def test_compact_trigger(tmp_path: Path) -> None:
    agent = AdvancedAgent(make_config(tmp_path), force_offline=True)
    agent.reply("learner", "long", "Tôi tên là Hải Yến.")
    last_message = ""
    for index in range(10):
        last_message = f"Đoạn {index}: " + "Bối cảnh kỹ thuật cần tóm tắt. " * 20
        result = agent.reply("learner", "long", last_message)
    context = agent.compact_memory.context(thread_key("learner", "long"))
    assert context["messages"] == [{"role": "user", "content": last_message},
                                   {"role": "assistant", "content": result["response"]}]
    assert "Hải Yến" in context["summary"]
    assert context["compactions"] == agent.compaction_count("long") > 0
    assert agent.compaction_count("unseen") == 0


def test_cross_session_recall(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    baseline = BaselineAgent(config, force_offline=True)
    advanced = AdvancedAgent(config, force_offline=True)
    for agent in (baseline, advanced):
        agent.reply("learner", "old", "Tôi tên là Hải Yến. Tôi ở Hội An.")
        assert "Hải Yến" in agent.reply("learner", "old", "Tôi tên gì?")["response"]
    restarted = AdvancedAgent(config, force_offline=True)
    answer = restarted.reply("learner", "fresh", "Tên mình và nơi ở là gì?")["response"]
    assert "Hải Yến" in answer and "Hội An" in answer
    assert "Hải Yến" not in baseline.reply("learner", "fresh", "Tôi tên gì?")["response"]
    assert baseline.memory_file_size("learner") == 0
    assert "Hải Yến" not in restarted.reply("stranger", "fresh", "Tôi tên gì?")["response"]


def test_compact_reduces_prompt_load_on_long_thread(tmp_path: Path) -> None:
    config = make_config(tmp_path)
    baseline = BaselineAgent(config, force_offline=True)
    advanced = AdvancedAgent(config, force_offline=True)
    for index in range(20):
        text = f"Đoạn {index}: " + "Giải thích hệ thống và các ràng buộc vận hành. " * 20
        for agent in (baseline, advanced):
            agent.reply("learner", "long", text)
    assert advanced.compaction_count("long") > 0
    assert 0 < advanced.prompt_token_usage("long") < baseline.prompt_token_usage("long")


@pytest.mark.parametrize("agent_class", [BaselineAgent, AdvancedAgent])
def test_same_thread_id_does_not_leak_across_users(tmp_path: Path, agent_class) -> None:
    agent = agent_class(make_config(tmp_path), force_offline=True)
    agent.reply("first", "shared", "Tôi tên là Hải Yến.")
    assert "Hải Yến" not in agent.reply("second", "shared", "Tôi tên gì?")["response"]
    assert "Hải Yến" in agent.reply("first", "shared", "Tôi tên gì?")["response"]


@pytest.mark.parametrize("agent_class", [BaselineAgent, AdvancedAgent])
def test_prompt_counts_current_message_once(tmp_path: Path, agent_class) -> None:
    config = replace(make_config(tmp_path), compact_threshold_tokens=100000)
    agent = agent_class(config, force_offline=True)
    message = "Xin chào"
    first = agent.reply("learner", "one", message)
    assert first["prompt_tokens"] == estimate_tokens(message)
    second = agent.reply("learner", "one", message)
    assert second["prompt_tokens"] == 2 * estimate_tokens(message) + estimate_tokens(first["response"])
    assert agent.prompt_token_usage("one") == first["prompt_tokens"] + second["prompt_tokens"]
    assert agent.token_usage("one") == 2 * estimate_tokens(message) + estimate_tokens(first["response"]) + estimate_tokens(second["response"])


def test_recall_without_question_mark_does_not_rewrite_profile(tmp_path: Path) -> None:
    agent = AdvancedAgent(make_config(tmp_path), force_offline=True)
    agent.reply("learner", "learn", "Tôi tên là Hải Yến. Tôi nuôi mèo tên Mun.")
    agent.reply("learner", "learn", "Đồ uống yêu thích là trà sen.")
    before = agent.profile_store.read_text("learner")
    answer = agent.reply("learner", "recall", "Nhắc lại giúp mình: tên, đồ uống yêu thích và mình nuôi con gì.")["response"]
    assert "Hải Yến" in answer and "Mun" in answer and "trà sen" in answer
    assert agent.profile_store.read_text("learner") == before
    answer = agent.reply("learner", "other", "Đã đổi phiên rồi, nhắc lại tên mình và mình nuôi con gì.")["response"]
    assert "Hải Yến" in answer and "Mun" in answer
    assert agent.profile_store.read_text("learner") == before
