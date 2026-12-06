# Decision table hit policy cases

The reference job runs all 33 cases from suites 0006, 0109, 0110 and 0112 through 0119. It reads each original DMN file and its expected results from the same pinned checkout. The suites cover PRIORITY, ANY, RULE ORDER, OUTPUT ORDER, plain COLLECT, MIN, SUM and COUNT. The local fees table also checks MAX. [Pinned DMN TCK](https://github.com/dmn-tck/tck/tree/ce9dbb4fd378cd5e07f38282dd32ad253b22d940/TestCases/compliance-level-2)

The local offers table checks ranked columns, unranked fields, a rank edit, equal outputs with different annotations, and a conflict between a number and a boolean. For an exact priority tie, Apache KIE 10.2.0 returns the first tied row. For OUTPUT ORDER it retains both rows in source order.

Suite 0113 verifies single-output ordering. Suite 0110 has two outputs. DMN 1.6 §8.2.11 describes how to rank compound outputs, but §10.3.2.10 restricts OUTPUT ORDER to a single output. SpiffWorkflow supports the compound case for interoperability with the TCK and Apache KIE. The TCK project discussed and accepted the original test. [DMN 1.6](https://www.omg.org/spec/DMN/1.6/PDF) · [TCK test review](https://github.com/dmn-tck/tck/pull/174#issuecomment-409173903)

The local fees table checks duplicate rows, their field pairs, decimal sums and defaults. Compare plain COLLECT as an unordered list with duplicates. DMN 1.6 specifies a default or null when no rule matches. Without a default, Apache KIE 10.2.0 returns an empty list for plain COLLECT and zero for COUNT. For matching outputs 20, 10 and 20, KIE returns 2 for COUNT. SpiffWorkflow counts all three outputs. The reference check records the KIE results in `kie_expected` for those cases. [DMN 1.6, §§8.2.11 and 10.3.2.10](https://www.omg.org/spec/DMN/1.6/PDF)

For MIN and MAX, a matched null among numeric outputs gives a null result in SpiffWorkflow. KIE reports an evaluation error for the same model. The reference check verifies both outcomes.

The normal test suite uses local fixtures. GitHub Actions gets the pinned TCK files. To repeat the optional reference check from the repository root, set `TCK_DIR` to the pinned checkout's `TestCases/compliance-level-2` directory. Use these commands to export the cases or check the installed SpiffWorkflow engine.

```sh
python -m tests.SpiffWorkflow.dmn.reference.policy_cases "$TCK_DIR" > policy-cases.json
python -m tests.SpiffWorkflow.dmn.reference.policy_cases "$TCK_DIR" --check
```

The boxed decision check runs the two literal decisions in TCK 0100 and the
original flat and nested contexts used by TCK 1146. It also runs the local quote
with a decimal, a date, duplicate list items, a null and two relation rows.
Both engines use the same expected JSON. [TCK 0100](https://github.com/dmn-tck/tck/tree/ce9dbb4fd378cd5e07f38282dd32ad253b22d940/TestCases/compliance-level-2/0100-feel-constants) · [TCK 1146](https://github.com/dmn-tck/tck/tree/ce9dbb4fd378cd5e07f38282dd32ad253b22d940/TestCases/compliance-level-3/1146-feel-context-put-function)

The same check runs the true and false branches in TCK 1150, both list results in
1151 and both iterations in 1152. The local pricing model calls one function
from two decisions, once by parameter name and once inside a loop. It also
checks an empty batch. [Pinned boxed examples](https://github.com/dmn-tck/tck/tree/ce9dbb4fd378cd5e07f38282dd32ad253b22d940/TestCases/compliance-level-3) · [Pricing model](../data/reusable_fee.dmn)
