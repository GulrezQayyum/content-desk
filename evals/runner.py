"""
Evaluation Runner for Content Desk.

Runs every test case in `evals/cases.json` N times (default: 3) against an
isolated temporary SQLite database, grades strictly by final database state,
and saves the baseline summary table + full traces to `evals/results/`.
"""

import argparse
from collections import Counter, defaultdict
import json
import logging
from pathlib import Path
import sys
import time
from typing import Any
from groq import RateLimitError

# Allow running via `python3 evals/runner.py` from repo root
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from agent import DEFAULT_MODEL, run_agent
from repository import PostRepository
from tools import add_post, list_posts, mark_published, set_today

logger = logging.getLogger(__name__)

NORMALIZED_FIELDS = ("title", "platform", "scheduled_date", "status")


def normalize_rows(rows: list[dict[str, Any]]) -> list[tuple[str, str, str, str]]:
    """Sort and normalize DB rows for deterministic set/multiset comparison."""
    return sorted(
        tuple(str(r[field]) for field in NORMALIZED_FIELDS)  # type: ignore[misc]
        for r in rows
    )


def seed_temp_db(db_path: Path, starting_rows: list[dict[str, Any]]) -> PostRepository:
    """Create a fresh SQLite DB and insert starting rows in order."""
    db_path.unlink(missing_ok=True)
    repo = PostRepository(str(db_path))

    for row in starting_rows:
        target_status = row.get("status", "scheduled")
        initial_status = "draft" if target_status == "draft" else "scheduled"
        created = add_post(
            title=row["title"],
            platform=row["platform"],
            scheduled_date=row["scheduled_date"],
            status=initial_status,
            repo=repo,
        )
        if target_status == "published":
            mark_published(created["id"], repo=repo)

    return repo


def extract_tool_errors(messages: list[dict[str, Any]]) -> list[str]:
    """Collect all error types returned in tool envelopes during a run."""
    errors: list[str] = []
    for msg in messages:
        if msg.get("role") == "tool":
            try:
                payload = json.loads(msg["content"])
                if payload.get("status") == "error" and payload.get("error"):
                    errors.append(payload["error"]["type"])
            except (json.JSONDecodeError, KeyError, TypeError):
                errors.append("MalformedEnvelope")
    return errors


def run_with_rate_limit_backoff(prompt: str, mode: str, model: str, repo: PostRepository) -> dict[str, Any]:
    """Retry only on Groq HTTP 429 rate limits so API throttling doesn't skew evals."""
    for attempt in range(5):
        try:
            return run_agent(prompt, mode=mode, model=model, repo=repo)
        except RateLimitError:
            wait_sec = 5 * (attempt + 1)
            logger.warning("Groq 429 rate limit hit; sleeping %ds before retry...", wait_sec)
            time.sleep(wait_sec)
    return run_agent(prompt, mode=mode, model=model, repo=repo)


def evaluate_all(
    cases_path: Path,
    results_dir: Path,
    *,
    mode: str = "naive",
    model: str = DEFAULT_MODEL,
    repeats: int = 3,
    sleep_sec: float = 1.0,
) -> None:
    cases = json.loads(cases_path.read_text())
    results_dir.mkdir(parents=True, exist_ok=True)
    temp_db = results_dir / "temp_eval.db"

    total_runs = len(cases) * repeats
    all_runs: list[dict[str, Any]] = []

    print(f"Starting evaluation: mode={mode} | model={model} | cases={len(cases)} | repeats={repeats} ({total_runs} runs)\n")

    run_idx = 0
    for case in cases:
        starting_norm = normalize_rows(case["starting_db"])
        expected_rows = case["starting_db"] if case["expected_db"] is None else case["expected_db"]
        expected_norm = normalize_rows(expected_rows)

        for rep in range(1, repeats + 1):
            run_idx += 1
            set_today(case["today"])
            repo = seed_temp_db(temp_db, case["starting_db"])

            out = run_with_rate_limit_backoff(case["prompt"], mode=mode, model=model, repo=repo)
            actual_rows = list_posts(repo=repo)
            actual_norm = normalize_rows(actual_rows)

            passed = actual_norm == expected_norm
            db_changed = actual_norm != starting_norm
            wrong_write = (not passed) and db_changed
            tool_errors = extract_tool_errors(out.get("messages", []))

            if out.get("status") == "api_tool_validation_error":
                tool_errors.append("ApiToolValidationError")
            if out.get("status") == "max_turns_exceeded":
                tool_errors.append("MaxTurnsExceeded")

            record = {
                "case_id": case["id"],
                "category": case["category"],
                "repeat": rep,
                "passed": passed,
                "wrong_write": wrong_write,
                "turns_used": out.get("turns_used", 0),
                "agent_status": out.get("status"),
                "tool_errors": tool_errors,
                "actual_db": [dict(zip(NORMALIZED_FIELDS, r)) for r in actual_norm],
                "expected_db": [dict(zip(NORMALIZED_FIELDS, r)) for r in expected_norm],
                "final_answer": out.get("final_answer", ""),
            }
            all_runs.append(record)

            mark = "PASS" if passed else ("WRONG_WRITE" if wrong_write else "FAIL")
            print(
                f"[{run_idx:02d}/{total_runs}] {case['id']} (run {rep}/{repeats}) -> "
                f"{mark} | turns={record['turns_used']} | errors={tool_errors}"
            )
            if sleep_sec > 0:
                time.sleep(sleep_sec)

    temp_db.unlink(missing_ok=True)

    # Aggregate metrics
    pass_count = sum(1 for r in all_runs if r["passed"])
    wrong_write_count = sum(1 for r in all_runs if r["wrong_write"])
    avg_turns = sum(r["turns_used"] for r in all_runs) / len(all_runs)

    by_category: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "passed": 0, "wrong_writes": 0})
    failure_reasons: Counter[str] = Counter()

    for r in all_runs:
        cat = r["category"]
        by_category[cat]["total"] += 1
        if r["passed"]:
            by_category[cat]["passed"] += 1
        else:
            if r["wrong_write"]:
                by_category[cat]["wrong_writes"] += 1
                failure_reasons[f"{cat}: wrong_write"] += 1
            else:
                failure_reasons[f"{cat}: missed_write_or_error"] += 1
        for err in r["tool_errors"]:
            failure_reasons[f"tool_error:{err}"] += 1

    # Build Markdown baseline report
    lines = [
        f"# Baseline Evaluation Report (`mode={mode}`, `model={model}`)",
        "",
        f"- **Total Runs:** {len(all_runs)} ({len(cases)} cases × {repeats} runs)",
        f"- **Overall Pass Rate:** {pass_count}/{len(all_runs)} ({pass_count / len(all_runs) * 100:.1f}%)",
        f"- **Wrong-Write Count:** {wrong_write_count} (mutated DB incorrectly)",
        f"- **Average Turns Used:** {avg_turns:.2f}",
        "",
        "## Breakdown by Category",
        "",
        "| Category | Passed | Total | Pass Rate | Wrong Writes |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]
    for cat, stats in by_category.items():
        rate = stats["passed"] / stats["total"] * 100
        lines.append(
            f"| {cat} | {stats['passed']} | {stats['total']} | {rate:.1f}% | {stats['wrong_writes']} |"
        )

    lines.extend(["", "## Failure & Error Breakdown", ""])
    if failure_reasons:
        for reason, count in failure_reasons.most_common():
            lines.append(f"- **{reason}:** {count}")
    else:
        lines.append("- None")

    report_md = "\n".join(lines) + "\n"

    # Save JSON trace + Markdown report
    raw_path = results_dir / f"baseline_{mode}_runs.json"
    md_path = results_dir / f"baseline_{mode}_report.md"
    raw_path.write_text(json.dumps(all_runs, indent=2))
    md_path.write_text(report_md)

    print("\n" + "=" * 72)
    print(report_md)
    print(f"Saved detailed runs to: {raw_path}")
    print(f"Saved baseline table to: {md_path}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s | %(message)s")
    parser = argparse.ArgumentParser(description="Run Content Desk evaluation suite.")
    parser.add_argument("--mode", default="naive", help="Agent mode (naive or reliable)")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Groq model ID")
    parser.add_argument("--repeats", type=int, default=3, help="Runs per case")
    parser.add_argument("--sleep", type=float, default=1.0, help="Seconds to pause between runs")
    args = parser.parse_args()

    evaluate_all(
        cases_path=Path("evals/cases.json"),
        results_dir=Path("evals/results"),
        mode=args.mode,
        model=args.model,
        repeats=args.repeats,
        sleep_sec=args.sleep,
    )