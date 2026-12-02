from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
import re
import json

from vi_text import find_known_locations, normalize_text, split_sentences

# Schema gợi ý (CHO SẴN): các field mà câu hỏi recall trong `lab/raw-data/` cần tới.
# Không bắt buộc lưu đúng dạng key-value này (lưu câu khẳng định nguyên văn rồi truy xuất
# theo từ khoá cũng được); tách fact thành field có cấu trúc là hướng bonus "Entity extraction".
PROFILE_FIELDS = {
    "name": "Tên",
    "location": "Nơi ở hiện tại",
    "profession": "Nghề nghiệp hiện tại",
    "response_style": "Style trả lời mong muốn",
    "interests": "Mối quan tâm kỹ thuật",
    "favorite_drink": "Đồ uống yêu thích",
    "favorite_food": "Món ăn yêu thích",
    "pet": "Thú cưng",
}


def estimate_tokens(text: str) -> int:
    """Estimate one token per four characters, rounded up (not API billing)."""
    return (len(text.strip()) + 3) // 4


@dataclass
class UserProfileStore:
    """UTF-8 profiles, isolated even on case-insensitive filesystems."""

    root_dir: Path

    def path_for(self, user_id: str) -> Path:
        if not isinstance(user_id, str) or not user_id.strip():
            raise ValueError("user_id must be a non-empty string")
        # Hash the full ID: separators cannot escape root or cause slug collisions.
        root = Path(self.root_dir).resolve()
        folder = sha256(user_id.encode("utf-8")).hexdigest()
        path = root / folder / "User.md"
        if not path.resolve().is_relative_to(root):
            raise ValueError("Profile path escapes root_dir")
        return path

    def read_text(self, user_id: str) -> str:
        path = self.path_for(user_id)
        if not path.exists():
            return ""
        with path.open(encoding="utf-8", newline="") as profile:
            return profile.read()

    def write_text(self, user_id: str, content: str) -> Path:
        path = self.path_for(user_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="")
        return path

    def edit_text(self, user_id: str, search_text: str, replacement: str) -> bool:
        content = self.read_text(user_id)
        if not search_text or search_text not in content:
            return False
        self.write_text(user_id, content.replace(search_text, replacement, 1))
        return True

    def file_size(self, user_id: str) -> int:
        path = self.path_for(user_id)
        return path.stat().st_size if path.exists() else 0

    def facts(self, user_id: str) -> dict[str, str]:
        return profile_facts(self.read_text(user_id))

    def update_facts(self, user_id: str, updates: dict[str, str]) -> None:
        """Replace superseded fields while preserving unrelated markdown notes."""
        if not updates:
            return
        content = self.read_text(user_id)
        facts = merge_facts(profile_facts(content), updates)
        notes = [line for line in content.splitlines() if not profile_facts(line)]
        lines = notes + [f"- {key}: {facts[key]}" for key in PROFILE_FIELDS if key in facts]
        self.write_text(user_id, "\n".join(lines).strip() + "\n")


def profile_facts(text: str) -> dict[str, str]:
    """Read the same structured fields from profile markdown or a summary."""
    facts = {}
    for line in text.splitlines():
        key, separator, value = line.removeprefix("- ").partition(": ")
        if separator and key in PROFILE_FIELDS and value.strip():
            facts[key] = value.strip()
    return facts


def merge_facts(facts: dict[str, str], updates: dict[str, str]) -> dict[str, str]:
    """Share correction and supplemental-style semantics across both agents."""
    merged = dict(facts)
    for key, value in updates.items():
        if key not in PROFILE_FIELDS:
            continue
        value = normalize_text(value)
        if key == "response_style" and re.match(r"(?:còn|thêm)\b", value, re.IGNORECASE) and key in merged:
            value = merged[key] + "; " + value if value not in merged[key] else merged[key]
        merged[key] = value
    return merged


def thread_key(user_id: str, thread_id: str) -> str:
    """Unambiguous user/thread pair; IDs may themselves contain separators."""
    return json.dumps([user_id, thread_id], ensure_ascii=False)


def is_memory_query(message: str) -> bool:
    """Recall requests remain questions even when the user omits a '?'."""
    text = normalize_text(message).casefold()
    return bool("?" in text or re.search(
        r"\b(?:gì|ở đâu|như thế nào|phải không|đúng không|nhắc lại|tóm tắt|nhớ lại|là ai)\b"
        r"|^(?:bạn\s+)?(?:(?:hãy|thử)\s+)?(?:nhắc lại|tóm tắt|kể lại)\b", text
    ))


def profile_response(facts: dict[str, str], message: str) -> str:
    """Deterministic recall from available facts only, without expected answers."""
    question = normalize_text(message).casefold()
    if not is_memory_query(message):
        return "Đã ghi nhận thông tin."
    keywords = {
        "name": r"\btên\b|\blà ai\b",
        "location": r"\b(?:ở đâu|nơi ở|đang ở|sống|còn ở|hiện đang ở)\b",
        "profession": r"\b(?:nghề|nghề nghiệp|công việc|làm gì)\b",
        "response_style": r"\b(?:style|kiểu trả lời|cách trả lời|trả lời.*(?:nào|thích))\b",
        "interests": r"\b(?:quan tâm|sở thích|kỹ thuật chính)\b",
        "favorite_drink": r"\b(?:đồ uống|uống gì|thích uống)\b",
        "favorite_food": r"\b(?:món ăn|ăn gì|thích ăn)\b",
        "pet": r"\b(?:nuôi|thú cưng|con gì)\b",
    }
    selected = [key for key, pattern in keywords.items() if re.search(pattern, question)]
    if not selected and re.search(r"\b(?:tóm tắt|là ai|nhắc lại)\b", question):
        selected = list(PROFILE_FIELDS)
    answers = [f"{PROFILE_FIELDS[key]}: {facts[key]}" for key in selected if key in facts]
    return "; ".join(answers) + "." if answers else "Tôi chưa có thông tin này."


def extract_profile_updates(message: str) -> dict[str, str]:
    """Extract explicit Vietnamese self-descriptions; later assertions win.

    This is a conservative offline heuristic, not a general language parser.
    Questions, negated clauses, temporary travel and jokes are not profile facts.
    """
    updates: dict[str, str] = {}
    subject = r"(?:mình|tôi|tớ|em)"
    modifiers = r"(?:(?:hiện(?:\s+tại)?|bây giờ|giờ|đang|đã|vẫn|còn|cũng|rất)\s+)*"
    patterns = {
        "name": rf"(?:{subject}\s+tên(?:\s+là)?|tên(?:\s+của)?\s+{subject}\s+là)\s+(.+)",
        "location": rf"(?:{subject}\s+{modifiers}(?:sống\s+(?:tại|ở)|ở|chuyển\s+(?:đến|tới|về|sang)(?:\s+sống\s+(?:ở|tại))?)|nơi ở(?:\s+hiện tại)?(?:\s+của\s+{subject})?\s+là)\s+(?!làm\b)(.+)",
        "profession": rf"(?:{subject}\s+{modifiers}(?:làm(?:\s+(?:nghề|là))?|chuyển\s+sang\s+làm)|nghề(?:\s+nghiệp)?(?:\s+hiện tại)?(?:\s+của\s+{subject})?\s+(?:thì\s+)?(?:vẫn\s+)?là)\s+(?!việc\b)(.+)",
        "response_style": rf"(?:{subject}\s+{modifiers}(?:thích|muốn|ưu tiên)\s+(?:(?:bạn\s+)?trả lời|câu trả lời|cách trả lời|style(?:\s+trả lời)?)|hãy\s+trả lời|style trả lời(?:\s+cũng)?\s+vẫn\s+giữ nguyên:)\s+(.+)",
        "interests": rf"{subject}\s+{modifiers}(?:quan tâm(?:\s+(?:nhiều|nhất))?(?:\s+(?:đến|về|tới))?|hứng thú\s+với|thích(?:\s+tìm hiểu(?:\s+về)?)?)\s+(?!ăn\b|uống\b|trả lời\b|câu trả lời\b|cách\b)(.+)",
        "favorite_drink": rf"{subject}\s+(?:(?:rất|thường)\s+)?(?:thích|hay)\s+uống\s+(.+)",
        "favorite_food": rf"{subject}\s+(?:rất\s+)?thích\s+ăn\s+(.+)",
        "pet": rf"{subject}\s+(?:có\s+nuôi|đang\s+nuôi|nuôi)\s+(.+)",
    }
    for sentence in split_sentences(message):
        if is_memory_query(sentence) or re.search(
            r"\b(?:phải không|đúng không|có nhớ|tên gì|ở đâu|nghề gì|nếu|giả sử|có lẽ|câu đùa|nói đùa|đùa thôi)\b",
            sentence, re.IGNORECASE,
        ):
            continue
        # Split corrections before extraction, so the old value cannot survive.
        implied = r"(?:hiện|đang|giờ|bây giờ)\s+(?:ở|sống|làm|chuyển)"
        next_clause = rf"(?=(?:(?:giờ|hiện tại|bây giờ)\s+)?(?:{subject}|không|{implied}|nghề|nơi ở)\b)"
        clauses = re.split(r";|,\s*" + next_clause + r"|\b(?:nhưng|chứ|mà|và)\s+" + next_clause,
                           sentence, flags=re.IGNORECASE)
        correction_field = None
        for clause in clauses:
            clause = normalize_text(clause).strip(" .!:")
            negated = re.search(rf"{subject}\s+không còn\s+(làm|ở|sống ở)\b", clause, re.IGNORECASE)
            if negated:
                correction_field = "profession" if negated.group(1).casefold() == "làm" else "location"
            if correction_field:
                correction = re.match(rf"(?:giờ|bây giờ|hiện tại)\s+(?:{subject}\s+)?chuyển sang\s+(.+)", clause, re.IGNORECASE)
                if correction and not re.match(r"(?:làm|sống|ở)\b", correction.group(1), re.IGNORECASE):
                    verb = "làm" if correction_field == "profession" else "ở"
                    clause = f"Mình {verb} {correction.group(1)}"
            if re.search(r"\b(?:không|chưa|chẳng|đi họp|công tác|du lịch|tạm thời|chỉ là)\b", clause, re.IGNORECASE):
                continue
            if re.match(implied, clause, re.IGNORECASE):
                clause = "Mình " + clause
            # Explicit favorite labels do not need a repeated personal pronoun.
            favorite = re.search(rf"\b(đồ uống|món ăn)\s+yêu thích(?:\s+của\s+{subject})?\s*(?:là\s+|:\s*)(.+)", clause, re.IGNORECASE)
            if favorite:
                key = "favorite_drink" if favorite.group(1).casefold() == "đồ uống" else "favorite_food"
                updates[key] = favorite.group(2).strip(" .!:")
            for key, pattern in patterns.items():
                match = re.search(r"\b" + pattern, clause, re.IGNORECASE)
                if match:
                    value = match.group(1).strip(" .!:")
                    if key == "location":
                        locations = find_known_locations(value)
                        if locations:
                            value = locations[0][0]
                    elif key == "profession":
                        value = re.split(r"\s+(?:cho|để|với)\s+", value, maxsplit=1, flags=re.IGNORECASE)[0]
                    if value:
                        updates[key] = value
    return updates


def summarize_messages(messages: list[dict[str, str]], max_items: int = 6) -> str:
    """Keep stable facts plus bounded excerpts; assistant text is not user truth.

    Structured summary lines can be merged again without losing older facts.
    max_items bounds contextual notes, independently of the eight profile fields.
    """
    facts: dict[str, str] = {}
    notes: list[str] = []
    for message in messages:
        role, content = message["role"], message["content"]
        if role == "summary":
            for line in content.splitlines():
                key, separator, value = line.removeprefix("- ").partition(": ")
                if separator and key in PROFILE_FIELDS:
                    facts[key] = value
                elif line.startswith("Note: "):
                    notes.append(line[6:])
        elif role == "user":
            updates = extract_profile_updates(content)
            facts = merge_facts(facts, updates)
            if not updates:
                # Avoid retaining an entire repeated/long message in the summary.
                text = normalize_text(content)
                if text:
                    notes.append(text[:120] + ("…" if len(text) > 120 else ""))
    unique_notes = list(dict.fromkeys(notes))
    lines = [f"- {key}: {value}" for key, value in facts.items()]
    if max_items > 0:
        lines.extend(f"Note: {note}" for note in unique_notes[-max_items:])
    if not lines and messages:
        lines.append("Đã nén lịch sử không có fact người dùng ổn định.")
    return "\n".join(lines)


@dataclass
class CompactMemoryManager:
    """Per-thread summaries and exact recent messages, compacted above threshold."""

    threshold_tokens: int
    keep_messages: int
    state: dict[str, dict[str, object]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.threshold_tokens < 0 or self.keep_messages < 0:
            raise ValueError("Compact threshold and keep_messages must be non-negative")

    def append(self, thread_id: str, role: str, content: str) -> None:
        thread = self.state.setdefault(thread_id, {"messages": [], "summary": "", "compactions": 0})
        messages = thread["messages"]
        messages.append({"role": role, "content": content})
        tokens = estimate_tokens(thread["summary"]) + sum(estimate_tokens(m["content"]) for m in messages)
        if tokens <= self.threshold_tokens or len(messages) <= self.keep_messages:
            return
        split_at = len(messages) - self.keep_messages
        older = messages[:split_at]
        previous = [{"role": "summary", "content": thread["summary"]}] if thread["summary"] else []
        thread["summary"] = summarize_messages(previous + older)
        thread["messages"] = messages[split_at:]
        thread["compactions"] += 1

    def context(self, thread_id: str) -> dict[str, object]:
        thread = self.state.get(thread_id, {"messages": [], "summary": "", "compactions": 0})
        # A caller inspecting context must not be able to corrupt stored history.
        return {**thread, "messages": [dict(message) for message in thread["messages"]]}

    def compaction_count(self, thread_id: str) -> int:
        return self.state.get(thread_id, {}).get("compactions", 0)
