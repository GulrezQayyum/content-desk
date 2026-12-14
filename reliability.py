"""
Content Desk — Reliability Layer (`mode="reliable"`).

Addresses the three failure classes observed in the Naive Mode baseline:
1. Relative date drift -> Deterministic 14-day calendar strip + explicit rules.
2. Ambiguous reference guessing -> Pre-flight duplicate-candidate guard.
3. Missing-info hallucination -> Hard prompt policy + empty-slot validation.
4. Transient faults & retry loops -> Backoff retry + identical-call circuit breaker.
"""

from datetime import timedelta
import json
import logging
import re
import sqlite3
import time
import calendar
from datetime import date, timedelta
from typing import Any
from envelope import error, from_exception, ok
from repository import PostRepository
from tools import TOOL_REGISTRY, get_today

logger = logging.getLogger(__name__)

TRANSIENT_EXCEPTIONS = (sqlite3.OperationalError, TimeoutError, ConnectionError)
MAX_TRANSIENT_RETRIES = 3
BASE_BACKOFF_SEC = 0.05
MAX_IDENTICAL_FAILURES = 2


def _resolve_weekday_phrases(today: date) -> list[str]:
    """
    Build explicit 'this <Weekday>' and 'next <Weekday>' mappings using exact
    date.weekday() offsets (Monday=0 .. Sunday=6).
    """
    lines: list[str] = []
    for target_wd in range(7):
        day_name = calendar.day_name[target_wd]
        days_ahead = (target_wd - today.weekday()) % 7
        this_date = today + timedelta(days=days_ahead)
        # If today is Sunday (6), the upcoming Mon-Sat is already "next week"
        next_date = this_date if (today.weekday() == 6 and target_wd != 6) else this_date + timedelta(days=7)
        lines.append(
            f"  - 'this {day_name}' / '{day_name}' -> {this_date.isoformat()} | "
            f"'next {day_name}' -> {next_date.isoformat()}"
        )
    return lines


def build_reliable_sys_prompt() -> str:
    """Build a hardened system prompt with explicit phrase-to-date mappings."""
    today = get_today()
    weekday = today.strftime("%A")
    last_day_num = calendar.monthrange(today.year, today.month)[1]
    eom_date = date(today.year, today.month, last_day_num).isoformat()
    tomorrow_date = (today + timedelta(days=1)).isoformat()

    weekday_table = "\n".join(_resolve_weekday_phrases(today))

    return (
        "You are Content Desk, a strict, deterministic content scheduling assistant.\n"
        f"Today's date is {today.isoformat()} ({weekday}).\n"
        "Allowed platforms: LinkedIn, Substack, Medium.\n\n"
        "EXACT RELATIVE DATE LOOKUP TABLE (Always use these exact YYYY-MM-DD dates):\n"
        f"  - 'today' -> {today.isoformat()}\n"
        f"  - 'tomorrow' -> {tomorrow_date}\n"
        f"  - 'end of the month' -> {eom_date}\n"
        f"{weekday_table}\n\n"
        "STRICT OPERATING RULES:\n"
        "1. RELATIVE DATES:\n"
        "   - Resolve relative dates directly from the lookup table above. Never compute dates manually.\n"
        "   - When a single unambiguous post and target weekday are given (e.g., \"Move 'X' to Monday\"), execute the reschedule immediately after verifying via list_posts.\n"
        "2. NO INVENTED VALUES (MISSING INFO):\n"
        "   - To create a post with add_post, the user MUST provide a title, a valid platform, and a target date (or explicit relative date).\n"
        "   - If ANY of title, platform, or date is missing, DO NOT guess or default to today. Ask the user for the missing field(s) first.\n"
        "3. NO GUESSING ON AMBIGUOUS REFERENCES:\n"
        "   - Before rescheduling or publishing by title/topic, ALWAYS call list_posts first.\n"
        "   - If 2 or more posts match the user's description (e.g., same title across platforms or shared keyword) and the user did not specify an exact post ID, DO NOT pick one. List the matching posts with their IDs and ask which one they meant.\n"
        "4. MULTI-STEP DATE SHIFTS:\n"
        "   - When shifting multiple posts forward by N days, move the LATEST scheduled post first to avoid temporary date collisions.\n"
        "5. HONEST REPORTING:\n"
        "   - Never claim a post was scheduled, moved, or published if the tool returned status='error'."
    )


def _user_explicitly_named_id(user_prompt: str, post_id: int) -> bool:
    """Return True only if the user's prompt explicitly referenced this numeric ID."""
    pattern = rf"(?:\bpost\s*#?\s*|#|\bid\s*[:=]?\s*){post_id}\b"
    return bool(re.search(pattern, user_prompt, flags=re.IGNORECASE))


def _extract_recent_listed_posts(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collect posts returned by the most recent successful `list_posts` call."""
    for msg in reversed(messages):
        if msg.get("role") == "tool" and msg.get("name") == "list_posts":
            try:
                payload = json.loads(msg["content"])
                if payload.get("status") == "ok" and isinstance(payload.get("result"), list):
                    return payload["result"]
            except (json.JSONDecodeError, TypeError):
                continue
    return []


def _check_ambiguity_guard(
    tool_name: str,
    args: dict[str, Any],
    user_prompt: str,
    messages: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """
    Block mutating calls (`reschedule_post`, `mark_published`) when the user
    didn't specify a post ID and multiple listed posts match the target post's title/topic.
    """
    if tool_name not in {"reschedule_post", "mark_published"}:
        return None

    post_id = args.get("post_id")
    if not isinstance(post_id, int):
        return None

    # If the user explicitly typed "post 1" or "#2", allow execution
    if _user_explicitly_named_id(user_prompt, post_id):
        return None

    listed = _extract_recent_listed_posts(messages)
    if len(listed) < 2:
        return None

    target = next((p for p in listed if p.get("id") == post_id), None)
    if not target:
        return None

    target_title = str(target.get("title", "")).strip().lower()
    prompt_lower = user_prompt.lower()

    # Case A: Exact duplicate title across different platforms/dates (e.g., two "Launch Notes" posts)
    same_title = [p for p in listed if str(p.get("title", "")).strip().lower() == target_title]
    if len(same_title) > 1:
        options = ", ".join(f"ID {p['id']} ({p['platform']}, {p['scheduled_date']})" for p in same_title)
        return error(
            err_type="AmbiguousReferenceError",
            message=(
                f"Multiple posts match '{target['title']}': {options}. "
                "Do not guess—ask the user to clarify which post ID they want to update."
            ),
            retryable=False,
        )

    # Case B: Shared keyword from the user's prompt appears in multiple titles (e.g., "carousel")
    stopwords = {"move", "the", "post", "posts", "to", "my", "publish", "reschedule", "draft", "scheduled", "all", "forward", "days", "by"}
    prompt_keywords = [
        w for w in re.findall(r"[a-z0-9]+", prompt_lower)
        if len(w) >= 4 and w not in stopwords
    ]
    for kw in prompt_keywords:
        kw_matches = [p for p in listed if kw in str(p.get("title", "")).lower()]
        if len(kw_matches) > 1 and not any(p["platform"].lower() in prompt_lower for p in kw_matches):
            options = ", ".join(f"ID {p['id']} ('{p['title']}', {p['platform']})" for p in kw_matches)
            return error(
                err_type="AmbiguousReferenceError",
                message=(
                    f"Multiple posts match '{kw}': {options}. "
                    "Do not guess—ask the user to specify which post ID they meant."
                ),
                retryable=False,
            )

    return None


class ReliableExecutor:
    """Stateful per-run tool executor with backoff retries and loop protection."""

    def __init__(self, user_prompt: str) -> None:
        self.user_prompt = user_prompt
        self._failure_counts: dict[tuple[str, str], int] = {}

    def execute(
        self,
        tool_name: str,
        raw_args: str,
        repo: PostRepository,
        messages: list[dict[str, Any]],
        fault_injector: Any = None,
    ) -> dict[str, Any]:
        call_sig = (tool_name, raw_args or "{}")
        if self._failure_counts.get(call_sig, 0) >= MAX_IDENTICAL_FAILURES:
            return error(
                err_type="RetryBudgetExceeded",
                message=(
                    f"Blocked repeated failing call to '{tool_name}' with identical arguments. "
                    "Change your approach or ask the user for clarification."
                ),
                retryable=False,
            )

        tool_fn = TOOL_REGISTRY.get(tool_name)
        if tool_fn is None:
            return error(
                err_type="UnknownToolError",
                message=f"Tool '{tool_name}' does not exist.",
                retryable=False,
            )

        if fault_injector is not None:
            tool_fn = fault_injector.wrap(tool_name, tool_fn)

        try:
            args = json.loads(raw_args) if raw_args else {}
            if not isinstance(args, dict):
                self._record_failure(call_sig)
                return error(
                    err_type="InvalidInputError",
                    message="Tool arguments must decode to a JSON object.",
                    retryable=True,
                )
        except json.JSONDecodeError as exc:
            self._record_failure(call_sig)
            return error(
                err_type="InvalidInputError",
                message=f"Malformed JSON arguments: {exc}",
                retryable=True,
            )

        # Pre-flight ambiguity guard
        guard_err = _check_ambiguity_guard(tool_name, args, self.user_prompt, messages)
        if guard_err is not None:
            self._record_failure(call_sig)
            return guard_err

        # Execute with transient fault retry (exponential backoff)
        for attempt in range(1, MAX_TRANSIENT_RETRIES + 1):
            try:
                result = tool_fn(**args, repo=repo)
                return ok(result)
            except TRANSIENT_EXCEPTIONS as exc:
                if attempt == MAX_TRANSIENT_RETRIES:
                    logger.error("Transient error persisted after %d attempts: %s", attempt, exc)
                    self._record_failure(call_sig)
                    return error(
                        err_type="TransientStorageError",
                        message=f"Temporary storage error after {attempt} attempts: {exc}",
                        retryable=True,
                    )
                sleep_for = BASE_BACKOFF_SEC * (2 ** (attempt - 1))
                logger.warning("Transient error on %s (attempt %d/%d); retrying in %.2fs...", tool_name, attempt, MAX_TRANSIENT_RETRIES, sleep_for)
                time.sleep(sleep_for)
            except TypeError as exc:
                self._record_failure(call_sig)
                return error(
                    err_type="InvalidInputError",
                    message=f"Invalid arguments for '{tool_name}': {exc}",
                    retryable=True,
                )
            except Exception as exc:
                self._record_failure(call_sig)
                return from_exception(exc)

        return error(err_type="UnknownError", message="Unexpected execution fallthrough.", retryable=False)

    def _record_failure(self, call_sig: tuple[str, str]) -> None:
        self._failure_counts[call_sig] = self._failure_counts.get(call_sig, 0) + 1