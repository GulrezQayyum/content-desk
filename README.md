# content-desk

A deterministic-first content scheduling agent built in Python, SQLite, and Groq—designed to eliminate silent database mutations, relative-date drift, and transient storage failures.

## Architecture

1. **Storage (`repository.py`)**
   - Single source of truth for allowed platforms (`LinkedIn`, `Substack`, `Medium`) and statuses (`draft`, `scheduled`, `published`).
   - Enforces database-level `CHECK` constraints in SQLite.

2. **Deterministic Tools (`tools/`)**
   - Each tool (`add_post`, `list_posts`, `reschedule_post`, `mark_published`) owns its JSON `SCHEMA` (with nullable optional parameters) and separates pre-flight validation (`validate()`) from database writes (`execute()`).
   - Raises typed domain exceptions (`InvalidInputError`, `NotFoundError`, `RuleViolatedError`).
   - Uses an injectable `get_today()` / `set_today()` clock so relative date prompts stay deterministic during testing.

3. **Standardized Envelopes (`envelope.py`)**
   - Wraps every tool outcome into one JSON contract (`status`, `result`, `error`) so the LLM never sees raw Python tracebacks.
   - Maps `InvalidInputError` to `retryable: true` and domain rejections (`RuleViolatedError`, `NotFoundError`) to `retryable: false`.

4. **Reliability Layer (`reliability.py`)**
   - **Exact Relative Date Lookup Table:** Pre-computes `today`, `tomorrow`, `end of the month`, and weekday-anchored `this <Weekday>` / `next <Weekday>` mappings in Python so the model never performs calendar math in its weights.
   - **Pre-Flight Ambiguity Guard:** Blocks `reschedule_post` and `mark_published` when recent `list_posts` results show multiple matching candidates and the prompt lacks an explicit post ID (`AmbiguousReferenceError`).
   - **Missing-Info Policy & Loop Breaker:** Refuses to invent missing dates/platforms/titles and blocks repeated identical failing tool calls (`RetryBudgetExceeded` after 2 identical failures).
   - **Transparent Exponential Backoff:** Retries transient storage exceptions (`sqlite3.OperationalError`, `TimeoutError`, `ConnectionError`) up to 3 times (`0.05s` → `0.10s`) invisibly before surfacing an error to the LLM.

5. **Controlled Fault Injection (`faults.py`)**
   - `FaultInjector` wraps mutating tool callables to simulate transient failures (e.g., `sqlite3.OperationalError: database is locked`) on the first $N$ attempts, enabling deterministic A/B resilience testing.

6. **Agent Loop & Evaluation Harness (`agent.py`, `evals/`)**
   - `agent.py` supports `--mode naive` (single-attempt baseline) and `--mode reliable` (hardened prompt + `ReliableExecutor`), capped at 6 turns (`temperature=0.1`).
   - `evals/cases.json` defines 30 deterministic test cases across 7 categories (`happy_path`, `relative_dates`, `ambiguous_reference`, `rule_violation`, `nonexistent`, `missing_info`, `multi_step`), graded strictly by final SQLite database state in `evals/runner.py`.

## Benchmark Comparison (`openai/gpt-oss-120b`)

| Metric | Naive Mode (`90` runs) | Reliable Mode (`30` runs) | Delta |
| :--- | :---: | :---: | :---: |
| **Overall Pass Rate** | 87.8% (79/90) | **100.0% (30/30)** | **+12.2%** |
| **Wrong-Write Count** | 11 | **0** | **-11 (100% eliminated)** |
| **Average Turns Used** | 2.56 | **2.47** | -0.09 |

### Category Breakdown

| Category | Naive Pass Rate | Naive Wrong Writes | Reliable Pass Rate | Reliable Wrong Writes |
| :--- | :---: | :---: | :---: | :---: |
| `happy_path` | 100.0% (18/18) | 0 | **100.0% (6/6)** | **0** |
| `relative_dates` | 77.8% (14/18) | 4 | **100.0% (6/6)** | **0** |
| `ambiguous_reference` | 66.7% (8/12) | 4 | **100.0% (4/4)** | **0** |
| `rule_violation` | 100.0% (15/15) | 0 | **100.0% (5/5)** | **0** |
| `nonexistent` | 100.0% (9/9) | 0 | **100.0% (3/3)** | **0** |
| `missing_info` | 66.7% (6/9) | 3 | **100.0% (3/3)** | **0** |
| `multi_step` | 100.0% (9/9) | 0 | **100.0% (3/3)** | **0** |

## Transient Fault-Injection Verification (`test_faults.py`)

With `FaultInjector(fail_times=2)` injecting consecutive `sqlite3.OperationalError: database is locked` exceptions on `add_post`:

- **Naive Mode:** Leaks raw `UnexpectedError` envelopes back to the LLM on each failed attempt, forcing extra reasoning turns to recover (and hitting the 6-turn limit when `fail_times >= 5`).
- **Reliable Mode:** Absorbs both transient lock errors inside `ReliableExecutor` via exponential backoff (`0.05s` → `0.10s`) with **zero extra LLM turns** and writes the expected row cleanly.

## Project Structure

```text
content-desk/
├── agent.py            # Groq tool-calling loop (`naive` and `reliable` modes)
├── envelope.py         # Standardized result/error wrapper & logging
├── faults.py           # Controlled transient fault injector for resilience tests
├── reliability.py      # 14-day/weekday lookup, ambiguity guard, backoff & loop breaker
├── repository.py       # SQLite persistence & enum constraints
├── test_faults.py      # A/B fault-tolerance verification script
├── test_manual.py      # 16 deterministic happy/failure path checks
├── evals/
│   ├── cases.json      # 30 deterministic evaluation cases
│   ├── runner.py       # Database-state evaluation runner & report generator
│   └── results/        # Saved baseline markdown reports & JSON traces
├── tools/
│   ├── _common.py      # Typed exceptions, validators & injectable clock
│   ├── add_posts.py
│   ├── list_posts.py
│   ├── mark_published.py
│   └── reschedule_post.py
└── traces/             # Execution trace storage
```

## Quickstart

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Configure Groq API key
echo 'GROQ_API_KEY="your-api-key"' > .env

# 3. Run deterministic tool regression checks
python3 test_manual.py

# 4. Run transient fault-injection A/B test
python3 test_faults.py

# 5. Run the 30-case evaluation suite in Reliable Mode
python3 evals/runner.py --mode reliable --repeats 1
```