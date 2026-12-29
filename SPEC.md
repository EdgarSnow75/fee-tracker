# What this is for
This program keeps every fee change entries and provides auditability by keeping the source of the change/entry, when it entered and who approved it. The Payment team can use it to answer what the current fee is for a channel, who approved a payment fee change with which source, etc. All data are madeup. 

## The Sources 
| Source | Channel | Percentage | Fixed fee | Start date | Between columns |
| --- | --- | --- | --- | --- | --- |
|maple | method | rate, a fraction: 0.03 means 3 percent | fixed_fee, in dollars	| effective, such as 2026-06-01	| comma |
| lotus	| Channel | Rate (%), in percent	| Fixed (USD), in dollars |	Valid from, day first: 01/07/2026 is 1 July	| semicolon |
|reef	| Service	| Share kept, in percent, with a % sign	| Fixed (cents): 5 means 0.05 dollars	| Starts, such as 1 Nov 2026	| comma |
| our_sheet | channel | percent, 1.2 means 1.2 percent | fixed, in dollars| from, y/m/d | comma |

### The checks

The checks run in two groups. The first group runs the first four checks all in order regardless of how many checks a row fails. Then, only if a row passes all the four checks in the first group, the second group runs the checks all in order and stops at the first failed check. A failed row may give up to 4 reasons for failing the checks. Two reasons must be concatenated with a semicolon and a space: "percent is not a number: n/a; start date is not a date: 31 Sep 2026" 

Check Group 1:
- The channel is one of ours
- The percentage is there and it is a number
- The fixed fee is there, and it is a number
- The start date is there, and it is a real date

Check Group 2:
- The rest

| Check on a row | Reason when it fails |
| --- | --- |
| The channel is one of ours | `unknown channel: Lotus Pay Later TH` |
| The percentage is there, and it is a number | `percent is missing`, or `percent is not a number: n/a` |
| The fixed fee is there, and it is a number | `fixed fee is missing`, or `fixed fee is not a number: x` |
| The start date is there, and it is a real date | `start date is missing`, or `start date is not a date: 31 Sep 2026` |
| We do not have it yet: no fee of this channel has the same percentage, fixed fee and start date | No reason. The row counts as already known |
| The percentage is from 0 to 100 | `percent is out of range: 280.00` |
| The percentage has at most two decimals. Zeroes at the end doesn't count | percent has more than two decimals: 3.005 |
| The fixed fee is 0 or more | `fixed fee is negative: -0.05` |
| The fixed fee has at most two decimals. Zeroes at the end doesn't count | fixed fee has more than two decimals: 2.009 |
| It starts after the latest fee, the one with no end date | `starts 2026-03-01, not after the latest fee, which starts 2026-06-01` |
| It changes something | `nothing changes: the fee is already 2.50% + 0.00` |
| The percentage is at most double and at least half of the latest one | `percent jumps from 1.90 to 19.00` |

## Saving
These are the rules when it comes to saving an entry to the database:
- Every row must end up with exactly one of the three ways: Saved (passed all checks), already known (fails we do not have it yet check) or refused(fails at least one other check)
    - To enforce that all rows end up in one of these three ways, the three row counts of each category must equal to the total number of rows
- When a new valid fee comes in, the old fee must be closed with the new fee's start date (valid_from) as its valid_to. The old fee must be not be changed in any other fashion and it is never deleted to maintain records.
- The source column of a fee must consists of the source file and the line where the fee change is mentioned such as lotus.csv line 9
- A refused row is kept in the refused_rows table and loading the exact source file first removes all matching rows in the refused_rows table.
- The loader reads a file, it is one transaction from reading to saving or refusing it so if anything happens in the middle, nothing must be saved or committed.
- A file that is missing one of the four column is not loaded at all and must be given an error message: "fees: lotus.csv: no column named Valid from" with exit code 1.
- Percentages and fixed fee are shown with two decimals

Example Output Layout:
lotus.csv: 9 rows read, 5 saved, 1 already known, 3 refused
  line 6: percent is not a number: n/a

channel            percent  fixed  since       10.00 costs
Coral Pay PH        no fee
Lotus QR TH           0.90   0.00  2026-01-01         0.09

Lotus Wallet MY
  2026-01-01 to 2026-07-01      1.80% + 0.05  lotus.csv line 3, entered by edgar
  2026-07-01 to further notice  1.90% + 0.05  lotus.csv line 5, entered by edgar

## Commands
These show the commands that the user should be able to run from a terminal and the examples of the outputs
- ``` fees demo --by NAME ``` This command should empty the tables, add the channels from data/channels.csv and loads the file of every source from data/files. NAME is the person that goes into the entered_by column in fee_versions and relevant tables
- ```fees load SOURCE FILE --by NAME ``` loads one source file. Again, NAME is the person that goes into the entered_by column in fee_versions and relevant tables
- ``` fees list ``` should show all the channels by name, with the fee that they are charging for today along with percentage of what they take from payments, the fixed fee that they take per payment, start date and what a payment of 10.00 dollar would cost which should be rounded to cents. Additional option ``` --on 2026-12-28 ``` would show another day. Any channel that does not have a valid fee should have "no fee".
- ``` fees history CHANNEL ``` should show the history of fees for one channel with the oldest first, including who entered it, what its source is and who approved it if anybody did. 