import logging
from pathlib import Path
from agent import run_agent
from faults import FaultInjector
from repository import PostRepository
from tools import list_posts, set_today

logging.basicConfig(level=logging.WARNING, format="%(levelname)s | %(message)s")
set_today("2026-11-18")

PROMPT = "Schedule a Substack post titled 'Resilience Test' for tomorrow."

for mode in ("naive", "reliable"):
    Path("fault_test.db").unlink(missing_ok=True)
    repo = PostRepository("fault_test.db")
    injector = FaultInjector(fail_times=2)

    out = run_agent(PROMPT, mode=mode, repo=repo, fault_injector=injector)
    rows = list_posts(repo=repo)
    print(f"MODE={mode:8s} | status={out['status']} | injected_faults={injector.injected_count} | db_rows={len(rows)}")

Path("fault_test.db").unlink(missing_ok=True)