# Decision table rehearsal

Use these synthetic invoices to review the same policy change in DMN and Python. The expected results in `cases.json` are fixed before either implementation runs. Each table uses DMN 1.6 and the standards execution profile.

| Decision | Change for the reviewer | Expected result |
| --- | --- | --- |
| Document review queue (`queue.dmn`, FIRST) | For an invoice with a missing purchase order, lower the threshold from **over $10,000** to **over $5,000**. | A low-confidence $7,500 invoice with a missing purchase order moves from **Data quality** to **AP approval**. Both rules now match. The AP rule comes first. |
| Invoice approval (`invoice.dmn`, PRIORITY) | Raise the automatic approval limit from **under $500** to **under $1,000**. | A $750 invoice changes from **review** to **approve** if the supplier’s bank details are unchanged. If the bank details changed, **review** outranks **approve**. |

Each pilot has six cases. They include the exact old and new thresholds. `policies.py` contains the Python versions. For the same change in Python, edit the default `threshold` in the applicable function. In Ed, change the corresponding input cell, save, reopen, and run the Business Rule Task with the saved revision approved. Keep the original model for comparison.

## Policy matrix

In `fees.dmn`, change the service fee from 10 to 30. All three rows match at three units. The two booking rows have equal fees. The output ranks are 30, 20, 10. At zero units every variant returns `null`. The table has no default. The matrix also tests one match and two equal matches.

| Policy | Three units before | Three units after |
| --- | --- | --- |
| UNIQUE | Overlap error | Overlap error |
| FIRST | 20 | 20 |
| ANY | Conflicting output error | Conflicting output error |
| PRIORITY | 20 | 30 |
| RULE ORDER | [20, 10, 20] | [20, 30, 20] |
| OUTPUT ORDER | [20, 20, 10] | [30, 20, 20] |
| COLLECT | Two 20s and one 10, in any order | Two 20s and one 30, in any order |
| COLLECT SUM | 50 | 70 |
| COLLECT COUNT | 3 | 3 |
| COLLECT MIN | 10 | 20 |
| COLLECT MAX | 20 | 30 |

Two separate edits check errors. Change the service fee to 40 for PRIORITY to test an unranked value. Enter `"bad"` for COLLECT SUM to test an invalid numeric output. Both tasks must report the error and preserve the previous workflow result. A PRIORITY table needs a ranked output column. Only COLLECT can have an aggregate operator.

In `desks.dmn`, Accounts and Quality have the same rank. Their names make the tie visible. PRIORITY selects Accounts, the first row. OUTPUT ORDER returns Accounts followed by Quality. Raise Quality from 20 to 30. Both policies must put Quality first.

From the repository root, run the Python and workflow checks with `python -m unittest tests.SpiffWorkflow.dmn.PolicyPilotTest`. To export the same inputs, edits and expected results for Ed, run `python tests/SpiffWorkflow/dmn/reference/pilot_cases.py > pilot-cases.json`. Set `ED_DMN_PILOT_CASES` to the absolute path to this file when running the Ed browser tests. Use `--policies` to select matrix rows for a particular release. Both invoice pilots are always included.

## Policy-owner review sheet

Use one sheet per change. Before either demonstration, have the owner record the expected outcomes and exceptions. Keep the two input sets identical. Record which implementation the owner saw first, the revision shown, and any AI assistance in each trial.

| Record | DMN | Python |
| --- | --- | --- |
| Model or code revision and tool version | | |
| Review start and approval time, including corrections | | |
| Minutes to approval, or reason approval was withheld | | |
| Exceptions missed on the first review and how they were found | | |
| Owner’s explanation of the old and new results and the deciding rule | | |

Record the date, reviewer role, and any difference between the two trials. Ask which exchange between people or tools removed work. Record the specific handoff, the cost or time saved, and how it was measured. Record “none” or “unknown” when applicable. Capture the owner's decision and the evidence used to make it.
