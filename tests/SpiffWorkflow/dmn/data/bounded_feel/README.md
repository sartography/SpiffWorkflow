# Bounded FEEL test cases

Both pilot models use COLLECT. At most one rule matches each input.

- **Routing** uses a score, the customer's tier, and a verification flag. The priority band starts at 10 and ends just before 20. The cases include a missing tier, an unknown flag, and a score that matches no rule.
- **Pricing** applies a 10% discount from 28 December 2026 through 4 January 2027. The cases cover both ends of the interval and the adjacent days. Three units at 0.10 cost 0.30 at the regular price and 0.27 during the discount.

`cases.json` gives the inputs and expected result lists. Its `tck` entries name each source suite and decision. The tests run the selected literal expression as the output of a one-rule COLLECT table. The input is always 1 and the rule always matches. The sources are pinned to DMN TCK revision `ce9dbb4fd378cd5e07f38282dd32ad253b22d940`. [Boolean constants](https://github.com/dmn-tck/tck/tree/ce9dbb4fd378cd5e07f38282dd32ad253b22d940/TestCases/compliance-level-2/0100-feel-constants) · [Conjunction](https://github.com/dmn-tck/tck/tree/ce9dbb4fd378cd5e07f38282dd32ad253b22d940/TestCases/compliance-level-3/0064-feel-conjunction) · [Membership and ranges](https://github.com/dmn-tck/tck/tree/ce9dbb4fd378cd5e07f38282dd32ad253b22d940/TestCases/compliance-level-3/0072-feel-in) · [Arithmetic](https://github.com/dmn-tck/tck/tree/ce9dbb4fd378cd5e07f38282dd32ad253b22d940/TestCases/compliance-level-3/0100-arithmetic)

Run the native acceptance check from the SpiffWorkflow repository root with its Python dependencies installed.

```sh
python -m unittest tests.SpiffWorkflow.dmn.reference.feel_cases
```

The DMN reference CI job runs the same cases with Apache KIE. To give another runtime the same models and expectations, export the case file.

```sh
python tests/SpiffWorkflow/dmn/reference/feel_cases.py > feel-cases.json
```
