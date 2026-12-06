# content-desk

A deterministic-first content scheduling agent built in Python, SQLite, and Groq.

## Architecture

1. **Storage (`repository.py`)**
   - Single source of truth for allowed platforms (`LinkedIn`, `Substack`, `Medium`) and statuses (`draft`, `scheduled`, `published`).
   - Enforces database-level `CHECK` constraints in SQLite.

2. **Deterministic Tools (`tools/`)**
   - Each tool (`add_post`, `list_posts`, `reschedule_post`, `mark_published`) owns its JSON `SCHEMA` (supporting nullable optional parameters) and separates pre-flight checks (`validate()`) from database writes (`execute()`).
   - Raises typed domain exceptions (`InvalidInputError`, `NotFoundError`, `RuleViolatedError`).
   - Uses an injectable `get_today()` / `set_today()` clock so relative date prompts stay deterministic during testing.

3. **Standardized Envelopes (`envelope.py`)**
   - Wraps every tool outcome into one JSON shape (`status`, `result`, `error`) so the LLM never receives raw Python exceptions.
   - Maps `InvalidInputError` to `retryable: true` and domain rejections (`RuleViolatedError`, `NotFoundError`) to `retryable: false`, while logging unexpected crashes cleanly.

4. **Agent Loop (`agent.py` — Naive Mode Baseline)**
   - Injects today's ISO date and weekday into the system prompt and enforces a hard cap of `6` turns at low temperature (`0.1`).
   - Executes one attempt per tool call with zero automatic retries and catches Groq schema validation errors (`BadRequestError`) cleanly.

5. **Evaluation Harness (`evals/`)**
   - `evals/cases.json`: 30 deterministic test cases across 7 categories (`happy_path`, `relative_dates`, `ambiguous_reference`, `rule_violation`, `nonexistent`, `missing_info`, `multi_step`).
   - `evals/runner.py`: Resets an isolated SQLite DB per run, executes each case 3 times (`90` runs total), grades strictly by final database state, and records pass rate, wrong writes, turns used, and error types.

## Baseline Benchmark (`mode=naive`, `openai/gpt-oss-120b`)

- **Overall Pass Rate:** 79/90 (87.8%)
- **Wrong-Write Count:** 11 (mutated DB incorrectly)
- **Average Turns Used:** 2.56
- **Primary Failure Modes:**
  - `relative_dates`: 4 wrong writes (`"next Friday"` / `"this Friday"` weekday drift)
  - `ambiguous_reference`: 4 wrong writes (silently picking one post when titles match)
  - `missing_info`: 3 wrong writes (inventing a date when omitted by the user)

## Project Structure

```text
content-desk/
├── agent.py            # Groq tool-calling loop (Naive Mode baseline)
├── envelope.py         # Standardized result/error wrapper & logging
├── repository.py       # SQLite persistence & enum constraints
├── test_manual.py      # 16 deterministic happy/failure path checks
├── evals/
│   ├── cases.json      # 30 deterministic evaluation cases
│   ├── runner.py       # 3x database-state evaluation runner
│   └── results/        # Saved baseline markdown reports & JSON traces
├── tools/
│   ├── _common.py      # Typed exceptions, validators & injectable clock
│   ├── add_posts.py
│   ├── list_posts.py
│   ├── mark_published.py
│   └── reschedule_post.py
└── traces/             # Execution trace storage

## Quick Start

# 1. Install dependencies
pip install -r requirements.txt

# 2. Configure Groq API key
echo 'GROQ_API_KEY="your-api-key"' > .env

# 3. Run deterministic tool regression checks
python3 test_manual.py

# 4. Run the agent in Naive Mode
python3 agent.py

# 5. Run the 30-case evaluation suite (3 repeats = 90 runs)
python3 evals/runner.py --mode naive --repeats 3
