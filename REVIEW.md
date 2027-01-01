# Loader
- A row of text becomes numbers and a date when it gets turned into a dict and assigned as cells using dict(zip()). For invalid entries like n/a in some columns, they would get rejected by the first four-check group run using parse_row and for a percent like 12%, it would get standardized to 12 in parse_row using the attributes from SourceFormat like percent_suffx. 
- Nothing would be left or saved if the program stopped between them because we perform this under a transaction.
- I just need to add that new format to be standardized to the exiting format by giving it a new entry to SOURCES
- The checks run in two groups because if only the first error check returns the reason, a person could fix that reason, run it again and face another error. So we need to add as many error reasons as we can before the person fixes them so that they don't need to do a lot of back and forth between the payment provider.

# Reader
- The reply is checked against the form after the LLM has filled the form fields and the form passes all checks including the group 2 checks from Part 1.
- The code knows there is a percentage in the notice by checking the numbers before a % or percentage. It would miss that if there is no % or pecentage written after the percent numbers like 0.0028 for 2.8 percent.
- In the transaction of an approval, first, the database is locked, and a second check_fee is performed for that fee change. If it passes, the latest fee change valid_to becomes the new fee change's valid_from, the new fee change is added to fee_versions table and in the proposal, the fee change proposal is changed to approved. After all that, the transaction will be committed.    
- Claude found that some tests for the channel check was not passing because we were checking using country codes. The check has now switched to whole words that ignores capitial letters.
