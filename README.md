# Fee Tracker
When dealing with fees, they change all the time with different providers having different standards of writing them. Wrong entries such as wrongly formatted entries or worst, wrong fees can fail silently without raising any alarms. 

In order to solve this problem, I wrote a program with Claude Code. It makes sure every change or new entry in the fees table is auditable by keeping track of the start date, the source document/ proof for change and who approved the change. **All data in here are made-up**

## Outputs:
The files provided by the payment provders go in as the source and the loader's checks and rules refused invalid entries with reasons. These refused rows are saved in a refused_row table for record.
``` fees demo --by edgar  ```
``` 
maple.csv: 6 rows read, 4 saved, 0 already known, 2 refused
  line 5: starts 2026-03-01, not after the latest fee, which starts 2026-06-01
  line 6: percent is out of range: 280.00
lotus.csv: 9 rows read, 5 saved, 1 already known, 3 refused
  line 6: percent is not a number: n/a
  line 7: unknown channel: Lotus Pay Later TH
  line 8: percent jumps from 1.90 to 19.00
reef.csv: 7 rows read, 4 saved, 0 already known, 3 refused
  line 5: percent is missing
  line 6: fixed fee is negative: -0.05
  line 7: start date is not a date: 31 Sep 2026
our_sheet.csv: 3 rows read, 3 saved, 0 already known, 0 refused
```

## Current State
- The fees table: Done
- The table and rules in PostgreSQL: Done
- Loading the files of the providers (made-up) with guardrails: done
- Reading fee notices with a language model with checks in code and human-in-the-loop review: Planned
- Accuracy Verification Test on Twenty Test Notices: Planned

## Current Guardrails in the database
The guardrails, schema and any rules are put in by me personally. Claude writes the tests, and other scripts.
- Percentages must be between 0 to 100
- A fixed fee must be 0 or more (must be non-negative)
- An end date must not start before the start date
- Every fee has a source, a name and a start time
- Rejected rows are kept separately for record history

## How it is built
- Python 3.11
- PostgreSQL 
- SQLAlchemy
- Pytest
- Tables, schema, rules and guardrails written by me
- Claude Code writes most of the python and tests
- I review all code and any changes before committing to the repo