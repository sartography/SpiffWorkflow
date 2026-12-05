# PRIORITY and ANY reference cases

The reference job runs all nine cases from suites 0006, 0117 and 0118. It reads each original DMN file and its expected results from the same pinned checkout. The two PRIORITY suites cover a single output and a compound output with an unranked field. The ANY suite covers matching compound outputs. [Pinned DMN TCK](https://github.com/dmn-tck/tck/tree/ce9dbb4fd378cd5e07f38282dd32ad253b22d940/TestCases/compliance-level-2)

Six additional cases use the local offers table. They check the order of ranked columns, retention of an unranked field, a rank edit, equal outputs with different annotations, and a conflict between a number and a boolean. For an exact priority tie, Apache KIE 10.2.0 returns the first tied row. This case records that reference behavior.

From the repository root, set `TCK_DIR` to the pinned checkout's `TestCases/compliance-level-2` directory. To export the cases for another runtime or check the installed SpiffWorkflow engine, run:

```sh
python -m tests.SpiffWorkflow.dmn.reference.policy_cases "$TCK_DIR" > policy-cases.json
python -m tests.SpiffWorkflow.dmn.reference.policy_cases "$TCK_DIR" --check
```
