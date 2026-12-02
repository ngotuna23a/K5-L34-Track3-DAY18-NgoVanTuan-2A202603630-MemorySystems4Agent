from __future__ import annotations

from dataclasses import dataclass, replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
import unicodedata
from uuid import uuid4

from agent_advanced import AdvancedAgent
from agent_baseline import BaselineAgent
from config import load_config


@dataclass
class BenchmarkRow:
    agent_name: str
    agent_tokens_only: int
    prompt_tokens_processed: int
    recall_score: float
    response_quality: float
    memory_growth_bytes: int
    compactions: int


def load_conversations(path: Path) -> list[dict[str, Any]]:
    """Load the unmodified local dataset; agents never receive scoring metadata."""
    return json.loads(path.read_text(encoding="utf-8"))


def _coverage(answer: str, expected: list[str]) -> float:
    normalized = unicodedata.normalize("NFC", answer).casefold()
    return (sum(unicodedata.normalize("NFC", value).casefold() in normalized for value in expected)
            / len(expected)) if expected else 0.0


def recall_points(answer: str, expected: list[str]) -> float:
    """All expected substrings = 1, some = 0.5, none (or no targets) = 0."""
    coverage = _coverage(answer, expected)
    return 1.0 if coverage == 1 else 0.5 if coverage > 0 else 0.0


def heuristic_quality(answer: str, expected: list[str]) -> float:
    """Q = 4 * substring coverage + 1 for a relevant answer <= 600 chars.

    This measures target coverage and brevity, not semantic correctness.
    """
    coverage = _coverage(answer, expected)
    return 4 * coverage + float(coverage > 0 and len(answer) <= 600)


def run_agent_benchmark(agent_name: str, agent, conversations: list[dict[str, Any]], config) -> BenchmarkRow:
    """Recall immediately after each conversation, with one new thread per query."""
    users = {conversation["user_id"] for conversation in conversations}
    before = sum(agent.memory_file_size(user) for user in users)
    threads = set()
    recall_scores, quality_scores = [], []
    namespace = uuid4().hex
    for index, conversation in enumerate(conversations):
        user = conversation["user_id"]
        training_thread = f"{namespace}:train:{index}"
        threads.add(training_thread)
        for message in conversation["turns"]:
            agent.reply(user, training_thread, message)
        for query_index, recall in enumerate(conversation["recall_questions"]):
            recall_thread = f"{namespace}:recall:{index}:{query_index}"
            threads.add(recall_thread)
            answer = agent.reply(user, recall_thread, recall["question"])["response"]
            recall_scores.append(recall_points(answer, recall["expected_contains"]))
            quality_scores.append(heuristic_quality(answer, recall["expected_contains"]))
    return BenchmarkRow(
        agent_name=agent_name,
        agent_tokens_only=sum(agent.token_usage(thread) for thread in threads),
        prompt_tokens_processed=sum(agent.prompt_token_usage(thread) for thread in threads),
        recall_score=sum(recall_scores) / len(recall_scores) if recall_scores else 0.0,
        response_quality=sum(quality_scores) / len(quality_scores) if quality_scores else 0.0,
        memory_growth_bytes=sum(agent.memory_file_size(user) for user in users) - before,
        compactions=sum(agent.compaction_count(thread) for thread in threads),
    )


def format_rows(rows: list[BenchmarkRow]) -> str:
    headers = ["Agent", "Agent tokens only", "Prompt tokens processed", "Cross-session recall",
               "Response quality", "Memory growth (bytes)", "Compactions"]
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"]
    for row in rows:
        values = [row.agent_name, str(row.agent_tokens_only), str(row.prompt_tokens_processed),
                  f"{row.recall_score:.4f}", f"{row.response_quality:.3f}",
                  str(row.memory_growth_bytes), str(row.compactions)]
        lines.append("| " + " | ".join(values) + " |")
    return "\n".join(lines)


def main() -> None:
    """Run both offline suites with fresh, temporary state for every agent."""
    root = Path(__file__).resolve().parents[2]
    config = load_config(root)
    suites = [("Standard benchmark", "conversations.json"),
              ("Long-context stress benchmark", "advanced_long_context.json")]
    for title, filename in suites:
        conversations = load_conversations(root / "lab/raw-data" / filename)
        with TemporaryDirectory(prefix="memory-lab-") as directory:
            rows = []
            for name, agent_class in (("Baseline", BaselineAgent), ("Advanced", AdvancedAgent)):
                suite_config = replace(config, state_dir=Path(directory) / name)
                agent = agent_class(suite_config, force_offline=True)
                rows.append(run_agent_benchmark(name, agent, conversations, suite_config))
        print(f"\n## {title}")
        turns = sum(len(item["turns"]) for item in conversations)
        recalls = sum(len(item["recall_questions"]) for item in conversations)
        print(f"{len(conversations)} conversations / {turns} training turns / {recalls} recall questions\n")
        print(format_rows(rows))


if __name__ == "__main__":
    main()
