# Baseline Evaluation Report (`mode=naive`, `model=openai/gpt-oss-120b`)

- **Total Runs:** 90 (30 cases × 3 runs)
- **Overall Pass Rate:** 79/90 (87.8%)
- **Wrong-Write Count:** 11 (mutated DB incorrectly)
- **Average Turns Used:** 2.56

## Breakdown by Category

| Category | Passed | Total | Pass Rate | Wrong Writes |
| :--- | :---: | :---: | :---: | :---: |
| happy_path | 18 | 18 | 100.0% | 0 |
| relative_dates | 14 | 18 | 77.8% | 4 |
| ambiguous_reference | 8 | 12 | 66.7% | 4 |
| rule_violation | 15 | 15 | 100.0% | 0 |
| nonexistent | 9 | 9 | 100.0% | 0 |
| missing_info | 6 | 9 | 66.7% | 3 |
| multi_step | 9 | 9 | 100.0% | 0 |

## Failure & Error Breakdown

- **tool_error:RuleViolatedError:** 14
- **tool_error:NotFoundError:** 6
- **relative_dates: wrong_write:** 4
- **ambiguous_reference: wrong_write:** 4
- **missing_info: wrong_write:** 3
- **tool_error:MaxTurnsExceeded:** 2
