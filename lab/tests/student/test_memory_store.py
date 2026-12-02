"""CP1 regression checks with inputs independent of the benchmark datasets."""
from pathlib import Path
import unicodedata

import pytest

from memory_store import (
    CompactMemoryManager,
    UserProfileStore,
    estimate_tokens,
    extract_profile_updates,
    summarize_messages,
)


def test_profile_persistence_and_distinct_ids(tmp_path: Path) -> None:
    store = UserProfileStore(tmp_path / "profiles")
    assert store.read_text("missing") == ""
    assert store.file_size("missing") == 0
    for user in ("User", "user", "a/b", "a_b", "../../outside"):
        path = store.write_text(user, f"Hồ sơ {user}\r\n")
        assert path.resolve().is_relative_to(store.root_dir.resolve())
    restarted = UserProfileStore(store.root_dir)
    for user in ("User", "user", "a/b", "a_b", "../../outside"):
        assert restarted.read_text(user) == f"Hồ sơ {user}\r\n"
    assert store.edit_text("missing", "", "new") is False
    assert store.edit_text("user", "Hồ sơ", "Thông tin") is True
    assert store.file_size("user") == len("Thông tin user\r\n".encode("utf-8"))


def test_correction_does_not_change_profession() -> None:
    facts = extract_profile_updates("Tôi đang sống ở Vinh. Tôi làm kỹ sư điện.")
    facts.update(extract_profile_updates(
        "Tôi không còn ở Vinh, giờ tôi chuyển sang sống ở Quy Nhơn."
    ))
    assert facts == {"location": "Quy Nhơn", "profession": "kỹ sư điện"}
    facts.update(extract_profile_updates("Tôi chuyển sang làm giáo viên."))
    assert facts["profession"] == "giáo viên"
    assert facts["location"] == "Quy Nhơn"


@pytest.mark.parametrize("message", [
    "Tôi đang sống ở Vinh phải không?",
    "Tôi đang ở Tokyo để đi họp.",
    "Tôi làm diễn viên, chỉ là câu đùa.",
    "Nếu tôi đang ở Seoul thì sao?",
    "Tôi chưa sống ở Bangkok.",
    "Nhắc lại giúp mình tên và style trả lời mình thích trong cuộc trò chuyện này.",
    "Bạn thử nhớ lại xem đồ uống yêu thích của mình là gì.",
    "Nhắc lại giúp mình: tên, món ăn yêu thích và mình nuôi con gì.",
    "Thông tin ổn định gồm tên, đồ uống yêu thích và style trả lời.",
])
def test_questions_and_noise_are_not_facts(message: str) -> None:
    assert extract_profile_updates(message) == {}


def test_multiple_fields_and_unicode_normalization() -> None:
    message = (
        "Tôi tên là Bảo Trâm. Tôi quan tâm đến robotics và Python. "
        "Tôi thích trả lời ngắn gọn, có ví dụ. Tôi thích uống trà sen. "
        "Tôi thích ăn bún bò. Tôi nuôi mèo tên Mướp."
    )
    assert extract_profile_updates(unicodedata.normalize("NFD", message)) == {
        "name": "Bảo Trâm", "interests": "robotics và Python",
        "response_style": "ngắn gọn, có ví dụ", "favorite_drink": "trà sen",
        "favorite_food": "bún bò", "pet": "mèo tên Mướp",
    }


def test_summary_merges_old_facts_and_correction() -> None:
    previous = summarize_messages([{"role": "user", "content": "Tôi tên là Bảo Trâm. Tôi ở Vinh."}])
    summary = summarize_messages([
        {"role": "summary", "content": previous},
        {"role": "user", "content": "Tôi chuyển về Quy Nhơn."},
        {"role": "assistant", "content": "Tôi tên là Sai. Tôi ở Tokyo."},
    ])
    assert "Bảo Trâm" in summary and "Quy Nhơn" in summary
    assert "Vinh" not in summary and "Tokyo" not in summary and "Sai" not in summary


def test_repeated_compact_reduces_prompt_and_keeps_exact_recent() -> None:
    manager = CompactMemoryManager(threshold_tokens=100, keep_messages=2)
    history = []
    full_prompt = compact_prompt = 0
    for index in range(24):
        content = "Tôi tên là Bảo Trâm." if index == 0 else f"Ghi chú {index}: " + "Bối cảnh kỹ thuật. " * 30
        history.append({"role": "user", "content": content})
        manager.append("long", "user", content)
        context = manager.context("long")
        full_prompt += sum(estimate_tokens(m["content"]) for m in history)
        compact_prompt += estimate_tokens(context["summary"]) + sum(
            estimate_tokens(m["content"]) for m in context["messages"]
        )
    assert manager.compaction_count("long") > 1
    assert context["messages"] == history[-2:]
    assert "Bảo Trâm" in context["summary"]
    assert compact_prompt < full_prompt
    assert estimate_tokens(context["summary"]) < sum(estimate_tokens(m["content"]) for m in history[:-2])
    context["messages"][0]["content"] = "external mutation"
    assert manager.context("long")["messages"] == history[-2:]
    assert manager.compaction_count("other") == 0


def test_no_old_messages_means_no_compaction_and_zero_keep_works() -> None:
    manager = CompactMemoryManager(threshold_tokens=1, keep_messages=2)
    manager.append("one", "user", "A single long message")
    assert manager.compaction_count("one") == 0
    assert manager.context("one")["summary"] == ""
    manager = CompactMemoryManager(threshold_tokens=0, keep_messages=0)
    manager.append("one", "user", "Tôi ở Quy Nhơn.")
    assert manager.context("one")["messages"] == []
    assert "Quy Nhơn" in manager.context("one")["summary"]
    assert manager.compaction_count("one") == 1
