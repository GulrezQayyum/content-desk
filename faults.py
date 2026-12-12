"""
Content Desk — Controlled Transient Fault Injector (`faults.py`).

Wraps tool execution to inject simulated transient failures (e.g., SQLite
`database is locked` or `TimeoutError`) on the first N attempts of a call,
verifying that `ReliableExecutor` retries and recovers while Naive Mode fails.
"""

from collections import defaultdict
import sqlite3
from typing import Any, Callable


class FaultInjector:
    """
    Injects transient exceptions for the first `fail_times` invocations
    of targeted tools (or all mutating tools when `target_tools` is None).
    """

    def __init__(
        self,
        fail_times: int = 2,
        target_tools: set[str] | None = None,
        exc_factory: Callable[[], Exception] | None = None,
    ) -> None:
        self.fail_times = fail_times
        self.target_tools = target_tools or {"add_post", "reschedule_post", "mark_published"}
        self.exc_factory = exc_factory or (
            lambda: sqlite3.OperationalError("Simulated transient error: database is locked")
        )
        self._attempts: dict[str, int] = defaultdict(int)
        self.injected_count = 0

    def reset(self) -> None:
        """Reset per-run attempt counters."""
        self._attempts.clear()
        self.injected_count = 0

    def wrap(self, tool_name: str, tool_fn: Callable[..., Any]) -> Callable[..., Any]:
        """Return a wrapped tool callable that raises transient faults on early attempts."""
        if tool_name not in self.target_tools:
            return tool_fn

        def _wrapped(*args: Any, **kwargs: Any) -> Any:
            self._attempts[tool_name] += 1
            if self._attempts[tool_name] <= self.fail_times:
                self.injected_count += 1
                raise self.exc_factory()
            return tool_fn(*args, **kwargs)

        return _wrapped