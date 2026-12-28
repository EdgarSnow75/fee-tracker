# Commands
- Activate the virtual env: .fee_tracker_venv\Scripts\Activate.ps1
- Run all tests: python -m pytest -q
- Check formatting and style: ruff check .

# Conventions
- Money and percentages are in Decimal which are made from the text in the file. They should never be float.
- Each value reaches the SQL through a named parameter like :name
- Today and the current time are arguments which are never read inside a rule
- Tests must be in src/fee_tracker/tests without an __init__.py
- No new packages can be installed without asking first

# Gotchas
- Tests must always use the database: fee_tracker_test. They must never use fee_tracker database
- schema.sql and SPEC.md are mine so you must propose a change and wait for my confirmation on any edits on them
- No tests changes to make the code pass
- The commits are done by me
