# What this is for
This program keeps every fee change entries and provides auditability by keeping the source of the change/entry, when it entered and who approved it. The Payment team can use it to answer what the current fee is for a channel, who approved a payment fee change with which source, etc. All data are madeup. 

# Part 1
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
| The percentage has at most two decimals. Zeroes at the end doesn't count | `percent has more than two decimals: 3.005` |
| The fixed fee is 0 or more | `fixed fee is negative: -0.05` |
| The fixed fee has at most two decimals. Zeroes at the end doesn't count | `fixed fee has more than two decimals: 2.009` |
| It starts after the latest fee, the one with no end date | `starts 2026-03-01, not after the latest fee, which starts 2026-06-01` |
| It changes something | `nothing changes: the fee is already 2.50% + 0.00` |
| The percentage is at most double and at least half of the latest one | `percent jumps from 1.90 to 19.00` |

# Part 2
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



## Commands
These show the commands that the user should be able to run from a terminal and the examples of the outputs
- ``` fees demo --by NAME ``` This command should empty the tables, add the channels from data/channels.csv and loads the file of every source from data/files. NAME is the person that goes into the entered_by column in fee_versions and relevant tables
- ```fees load SOURCE FILE --by NAME ``` loads one source file. Again, NAME is the person that goes into the entered_by column in fee_versions and relevant tables
- ``` fees list ``` should show all the channels by name, with the fee that they are charging for today along with percentage of what they take from payments, the fixed fee that they take per payment, start date and what a payment of 10.00 dollar would cost which should be rounded to cents. Additional option ``` --on 2026-12-28 ``` would show another day. Any channel that does not have a valid fee should have "no fee".
- ``` fees history CHANNEL ``` should show the history of fees for one channel with the oldest first, including who entered it, what its source is and who approved it if anybody did. 

Example Output Layout:
``` fees load lotus lotus.csv --by edgar ```
lotus.csv: 9 rows read, 5 saved, 1 already known, 3 refused
  line 6: percent is not a number: n/a

``` fees list ```
channel            percent  fixed  since       10.00 costs
Coral Pay PH        no fee
Lotus QR TH           0.90   0.00  2026-01-01         0.09

``` fees history "Lotus Wallet MY"```
Lotus Wallet MY
  2026-01-01 to 2026-07-01      1.80% + 0.05  lotus.csv line 3, entered by edgar
  2026-07-01 to further notice  1.90% + 0.05  lotus.csv line 5, entered by edgar

# Part 3
## The Form
The form must have five fields:
sentence: str | Null
channel: Names(SELECT channel_name FROM channels ORDER BY id) | Null
percent: Decimal | Null
fixed: Decimal | Null
starts_on: date | Null

The order of the fields must be preserved. The LLM model will get the text of prompts/notice.txt with the names of the channels filled in, a Pydantic class with a structure of the above five fields as well as a Python text of the notice. Tempature is 0 and Seed should be 7 with thinking = none. 

### Commands
``` fees read PATH ... ``` can take a notice, many notices or a multiple notices inside a folder. It reads the .txt notices by name.

## Checks on Reply
The first two checks run first, in order, and the first one that fails is the only reason. If both pass, all the checks from "There is an entry for each column" down to the date should run, and every reason should be listed. The rules of check group 2 in part 1 run last, and only if no check before them has failed. A field that is null is not looked up in the notice, because most letters do not mention the fixed fee.
| Check	| Reason when it fails |
| --- | --- |
| The reply fits the form |	`the reply does not fit the form: percent` |
| It is not empty: there is a channel, a percentage or a fixed fee |	`no single fee change found` |
| There is an entry for each column: a channel, a start date, and a percentage or a fixed fee	| `no channel`, `no start date`, `no new fee` |
| The name of the channel, without the two letters of the country, stands in the notice. Capital letters do not count | `Reef Mobile is not in the notice` |
| The sentence stands in the notice, word for word. Line breaks and double spaces do not count | `the sentence is not in the notice` |
|The percentage stands in the notice, before a % sign or the word percent |	`28.00% is not in the notice` |
| The fixed fee stands in the notice, after USD or a dollar sign |	`0.10 dollars is not in the notice` |
| The date stands in the notice, written as 1 January 2027, 1 Jan 2027, January 1, 2027, 01/01/2027 or 2027-01-01 |	`2027-01-10 is not in the notice` |
| The rules of check group 2 in part 1, except "We do not have it yet" | The reasons of group 2 |

## Waiting or stopped
- If the notice does not mention a part like a missing fixed fee, the LLM model will put that field as null.The program must replace the null with the latest valid value for that field from that channel's history. 
- If the reply of the LLM passes every check, it gets the `waiting` status which waits for a person to approve it and add it to fee_versions tables from the proposals table.
- Any other replies must be in the `stopped` status with all the reasons for why it stopped listed. The person for approval will read the notice.
- If the notice names a percentage that is either not the latest fee (which means that fee does not match it) nor the new one (two percentages like 1.90 and 2.80 inside the same notice), we add a warning: ```the notice also names 1.90%; read it in full```
- Reading a notice will replace its proposal unless somebody has decided on approving, or refusing
- Example Output after ```fees read``` :
```
p1.txt: proposal 1, waiting
  Lotus Wallet TH: 2.50% + 0.00 -> 2.80% + 0.00, from 2027-01-01
p3.txt: proposal 3, stopped
  no single fee change found
```

## Review
Using ``` fees review --by NAME ``` goes through all the waiting proposals
- For each, it should show the channel, the fee now, the new fee, the sentence and any warning
  - ``` It asks approve, refuse or skip? [a/r/s] ```  with keyboard input from the user. If its refused, set the proposal to `refused`. Pressing skip will present another proposal after this one. 
  - An approval will perform the check_fee again because the fee may have changed since the proposal. If the check fails, the program prints `not saved:` with the reason and it must not change or add anything and the proposal will still wait. If this fee is already added, print `not saved:` with the reason `this fee is already in`.
- If the check_fee passes after an approval, in one transaction, it should mark the proposal, only if its still waiting (conditional check), changes the current fee's valid_to to the new_fee's valid_from and add the new fee. Set that proposal to `approved`
- source is the name of the notice, entered_by is fees read and approved_by is NAME
- When a fee cannot be saved, print ``` not saved: ``` with the reason (``` somebody else has already decided ``` if the proposal has been decided already by other people)
- After a proposal is approved or refused, print Proposal 2 Coral Pay PH fee change from 2.00% to 2.20% rejected (or approved), with a blank line before the next proposal. The fixed fee is also named when it changes.
- Each review decision is a transaction of its own and no transaction is open whil e the program waits for a user's answer. 
- Example Output:
```
proposal 1, from p1.txt
  channel   Lotus Wallet TH
  now       2.50% + 0.00, since 2026-11-15
  new       2.80% + 0.00, from 2027-01-01
  sentence  From 1 January 2027, the fee for Lotus Wallet in Thailand changes from 2.50% to 2.80%.
approve, refuse or skip? [a/r/s] 
```
## Settings and Errors:
- ``` FEES_MODEL ```, ``` FEES_MODEL_URL ``` and ``` FEES_MODEL_KEY ``` has defaults: ``` qwen3.5:4b ```, ```http://localhost:11434/v1 ``` and ```ollama```.
- If the model cannot be reached the error message should be ``` fees: the model does not answer at http://localhost:11434/v1. Is Ollama running? ``` with an exit code 1.