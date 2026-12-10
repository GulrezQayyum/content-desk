# Baseline Evaluation Report (`mode=reliable`, `model=openai/gpt-oss-120b`)

- **Total Runs:** 30 (30 cases × 1 runs)
- **Overall Pass Rate:** 30/30 (100.0%)
- **Wrong-Write Count:** 0 (mutated DB incorrectly)
- **Average Turns Used:** 2.47

## Breakdown by Category

| Category | Passed | Total | Pass Rate | Wrong Writes |
| :--- | :---: | :---: | :---: | :---: |
| happy_path | 6 | 6 | 100.0% | 0 |
| relative_dates | 6 | 6 | 100.0% | 0 |
| ambiguous_reference | 4 | 4 | 100.0% | 0 |
| rule_violation | 5 | 5 | 100.0% | 0 |
| nonexistent | 3 | 3 | 100.0% | 0 |
| missing_info | 3 | 3 | 100.0% | 0 |
| multi_step | 3 | 3 | 100.0% | 0 |

## Failure & Error Breakdown

- **tool_error:RuleViolatedError:** 2
- **tool_error:NotFoundError:** 1
- **tool_error:InvalidInputError:** 1
