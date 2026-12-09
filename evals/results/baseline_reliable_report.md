# Baseline Evaluation Report (`mode=reliable`, `model=openai/gpt-oss-120b`)

- **Total Runs:** 90 (30 cases × 3 runs)
- **Overall Pass Rate:** 86/90 (95.6%)
- **Wrong-Write Count:** 3 (mutated DB incorrectly)
- **Average Turns Used:** 2.40

## Breakdown by Category

| Category | Passed | Total | Pass Rate | Wrong Writes |
| :--- | :---: | :---: | :---: | :---: |
| happy_path | 18 | 18 | 100.0% | 0 |
| relative_dates | 14 | 18 | 77.8% | 3 |
| ambiguous_reference | 12 | 12 | 100.0% | 0 |
| rule_violation | 15 | 15 | 100.0% | 0 |
| nonexistent | 9 | 9 | 100.0% | 0 |
| missing_info | 9 | 9 | 100.0% | 0 |
| multi_step | 9 | 9 | 100.0% | 0 |

## Failure & Error Breakdown

- **relative_dates: wrong_write:** 3
- **tool_error:NotFoundError:** 3
- **tool_error:RuleViolatedError:** 2
- **relative_dates: missed_write_or_error:** 1
