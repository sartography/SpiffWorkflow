# DMN reference tests

## Named decision services and imports

The reference job runs seven direct service calls from TCK 0085 and both import cases from TCK 0086. It reads the original models, inputs and expected outputs from the pinned TCK checkout. The service checks compare the complete set of results returned to the caller. TCK cases `002_a`, `002_b` and `002_c` expect an error for a missing, null or wrongly typed input. Apache KIE 10.2.0 returns null for all three without an error, and emits a warning for the missing input. The exported cases retain the TCK error expectation for product tests. [TCK 0085](https://github.com/dmn-tck/tck/tree/ce9dbb4fd378cd5e07f38282dd32ad253b22d940/TestCases/compliance-level-3/0085-decision-services) · [TCK 0086](https://github.com/dmn-tck/tck/tree/ce9dbb4fd378cd5e07f38282dd32ad253b22d940/TestCases/compliance-level-3/0086-import)

The four local calls use two services in `Pricing` with `Units = 3`. `Prices` and `Fees` each define `Rate` with ID `rate`. The quote uses the private `Net` decision and both qualified rates. Its public results are `Total` and the date `Due`. The fee service returns only `Fee`.

| Approved price version | Quote total | Due (FEEL date) | Fee |
| --- | --- | --- | --- |
| v1 | 0.31 | 2026-12-14 | 0.12 |
| v2 | 0.46 | 2026-12-14 | 0.12 |

### Product replay test

`service_replay` runs the same scenario against a product test driver. Run it once per product boundary with a driver for SpiffWorkflow, the Ed browser worker or the Ed CLI. The driver starts a fresh runtime for each request, reads one JSON object on stdin and writes one JSON response to stdout. The fields below belong to the test driver. Use the product's public call result and its actual saved workflow to fill them. Preserve every public output key and its FEEL type. Read the digest from the product. Record each service evaluation in `invokedServices` by namespace and service ID. Record external model requests in `networkRequests`. [DMN-015](https://github.com/sartography/tasks/blob/main/systems/dmn-requirements.md#dmn-015-named-services-and-controlled-imports)

| Request | Driver action and response |
| --- | --- |
| `run` | Load `root` in `project`. Register the supplied local `catalog` with its versions and approved source hashes. Invoke `service` with `input`. Return `outputs` (a map of names to typed values), `graphDigest` and both probe lists. On the stale price approval, return `rejectedImport` with the offending namespace and an empty `outputs` map. |
| `pause` | Use the same binding. Pause immediately before the service runs. Return the real `snapshot`, its `graphDigest` and the empty `invokedServices` list. For the quote, also return `modelXml`, the source texts from its serialized dependency graph. |
| `resume` | Start catalog and network access probes before loading the snapshot. Deny and record attempts to resolve model dependencies externally, including failed attempts. Resume the workflow with only `snapshot`. Return `outputs`, `graphDigest`, `invokedServices`, `catalogReads` and `networkRequests`. The saved service must run exactly once. Both access lists must be empty. |

The test edits only the imported price file in the same directory, tries the old approval, then runs with the approved v2 source. It removes the catalog and all source files before either v1 workflow resumes. The quote digest must change on the new call and match its saved value on replay. The suite also checks that the full saved source contains the original import links and both target models. The native test `ServiceReplayContractTest` checks the fixtures and the assertions with deliberate bad observations. `NamedServiceTest` runs the contract with the Spiff and Camunda adapters. Ed runs the same contract in its installed worker and CLI using the `--stdio` driver.

From the repository root, set `TCK_TESTS` to the pinned checkout's `TestCases` directory. The second command takes an absolute path to a product test driver.

```sh
python -m tests.SpiffWorkflow.dmn.reference.service_cases "$TCK_TESTS" --check
python -m unittest tests.SpiffWorkflow.dmn.NamedServiceTest
python -m tests.SpiffWorkflow.dmn.reference.service_replay /path/to/product-test-driver
```

## Decision table hit policy cases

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
