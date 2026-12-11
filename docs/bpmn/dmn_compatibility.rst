DMN compatibility in SpiffWorkflow and Ed
=========================================

On 7 December 2026 SpiffWorkflow passed **725 of 3,437** execution cases.
Ed's installed decision-test worker passed **475 of 3,437**. Both ran the
same original DMN TCK files. The scorecard measures the bounded FEEL profile.
Full OMG DMN 1.6 conformance remains unverified for both products at all three levels.

:download:`Results by family, with the first counterexample and its expected result <dmn-families.tsv>`
and :download:`all case results and diagnostic messages (compressed JSON Lines) <dmn-cases.jsonl.gz>`
cover all 150 family directories and 172 test suites. Each row identifies the
product operation. The Ed execution score measures a case imported and run in
the decision-testing panel. The native execution score includes direct service
calls. Neither row measures an Arena deployment.

Builds and corpus
-----------------

* Native Python used the published `SpiffWorkflow 3.2.1a1796650615
  <https://pypi.org/project/SpiffWorkflow/3.2.1a1796650615/>`_ wheel,
  from `engine revision 89e650b <https://github.com/sartography/SpiffWorkflow/commit/89e650bd09729cceb2a7fda0140440c768a30adb>`_.
* Chromium loaded the Ed production artifact from revision
  ``fc095bf66c94225f3b9eca5d1a68c456f1f70b11``, deployment
  ``6ec39bda-ff65-4ac4-853a-40890a4e380e``. Its worker SHA-256 is
  ``ab13524b9b8fd3103bee8938809674aa4bc2bfd48db18e9f2d52366c6c5a89d5``.
  It installed the same published engine through
  `spiff-arena-common 0.1.60 <https://pypi.org/project/spiff-arena-common/0.1.60/>`_.
  Chromium ran a local copy of the deployed archive. A separate production
  build of the same revision reproduced all 28 files byte for byte.
* The `pinned TCK scoreboard <https://github.com/dmn-tck/tck/blob/ce9dbb4fd378cd5e07f38282dd32ad253b22d940/docs/index.html>`_
  contains 116 Level 2 cases and 3,321 Level 3 cases. Its 172 original suites
  all name models in the DMN 1.5 XML namespace. The suite labels describe
  the corpus. The separate Ed checks below exercise DMN 1.6 XML.
  The 42 cases in the TCK's non-compliant directory are outside the scoreboard.

.. list-table:: Original cases by product operation
   :header-rows: 1

   * - Product and operation
     - Passed
     - Failed
     - Unsupported
     - Unrun
   * - SpiffWorkflow, read model and required local models
     - 3,433
     - 2
     - 2
     - 0
   * - SpiffWorkflow, execute and compare expected outputs
     - 725
     - 590
     - 2,101
     - 21
   * - Ed worker, read the root model and list decisions
     - 3,434
     - 0
     - 3
     - 0
   * - Ed, import a single TCK case
     - 3,388
     - 3
     - 46
     - 0
   * - Ed, execute an imported case and check its results
     - 475
     - 677
     - 2,083
     - 202
   * - Trisotech Digital Enterprise Suite 13.2.0, submitted results
     - 3,407
     - 0
     - 0
     - 30
   * - Apache KIE Drools 10.2.0, submitted results
     - 3,388
     - 3
     - 0
     - 46

Each row totals **3,437**. Each input, result and error expectation comes from
the pinned XML. A multi-result case must match every result. The native
comparison preserves numeric types, list order, context keys, and duplicate
members of an unordered plain COLLECT result. Ed uses its installed typed
case importer and comparator. The browser receives one original test case at
a time, retaining the enclosing suite's namespaces, model name and labels.
This avoids rejecting unrelated cases in a suite when one uses a different
value type. An entire suite imported as one file can have a different outcome.

* **Passed** means the measured operation succeeded. For execution, it also
  means the outputs matched or the expected evaluation error was established.
  As in the TCK's Drools runner, which produced the KIE results, a native case
  that expects an error also passes when the decision returns null. Ed's case
  comparator requires a reported error, so the Ed row does not use this rule.
* **Failed** includes a different result and a rejection during a scored
  operation without an explicit unsupported feature. A failure can require
  investigation of the runtime, case interpretation or comparison.
* **Unsupported** records an explicit product limit, including a refused
  external model reference or an unsupported FEEL operation. Direct BKM calls
  have no native public entry point in this run.
* **Unrun** covers a case the harness could not represent or reach, a missing
  submission, or an expected error whose cause the Ed worker could not establish.
  An import failure leaves the dependent Ed execution unrun. Reading a root XML
  file does not check every decision or open its diagram.

Trisotech and KIE counts come from the case table for their submitted builds.
The `November scoreboard <https://github.com/dmn-tck/tck/blob/5cd912f281831bc535e710aba435e16de198028a/docs/index.html>`_
used 3,407 cases. Use the pinned table for a like-for-like comparison.

Where the gaps occur
--------------------

Both products passed 102 of 116 Level 2 execution cases. The other 14 hit
explicit limits. For example, the employment-status case uses a named input
type with allowed values. Both products decline that input type on this
decision. The original XML gives the expected employment-status sentence.
`Case 001 and its expectation <https://github.com/dmn-tck/tck/blob/ce9dbb4fd378cd5e07f38282dd32ad253b22d940/TestCases/compliance-level-2/0003-input-data-string-allowed-values/0003-input-data-string-allowed-values-test-01.xml>`_.

At Level 3, native execution passed 623 cases and Ed passed 373. Without the
null rule for expected errors, native execution passed 404 cases, and all 422
cases that passed on the previous native build passed again. Of those 84
additional passes, 48 came from FEEL membership tests, 14 from equality tests
and ten from boxed ``some`` and ``every`` expressions. The null rule adds 219
native passes, 180 of them in family 0100-arithmetic.

Ed retained all 395 execution passes from its 0.1.59 runner. Of its 80 new
passes, 48 came from membership tests, 14 from equality tests and six from
boxed ``some`` and ``every`` expressions. Ed also imported 143 more cases.

The native run has an observed failure or explicit limit in **110** families, and two
further families with only unrun gaps. Ed execution has observed failures or
limits in **109** families and eight further families with unrun gaps. Across
both execution boundaries, 111 distinct families have an observed failure or
limit, 117 have incomplete evidence and 33 passed completely in both products.
A TCK family is a directory. One missing language operation can affect many
directories. These counts replace the planning assumption of 8–12 families.
These families can share a cause and a fix.

Normative requirements and editor operations
---------------------------------------------

`OMG DMN 1.6 <https://www.omg.org/spec/DMN/1.6/PDF>`_ §2.1 assigns clauses
6–8 to Level 1, adds S-FEEL in clause 9 at Level 2, and requires full FEEL
in clause 10 at Level 3. Section 2.2 also addresses visual notation, decision
semantics and access to model attributes. The TCK has no execution denominator
for Level 1 and supplies no visual or authoring verdict.

In the deployed editor, **Add a new file** created a decision and decision
table in DMN 1.3 with a diagram shape. Ed edited, saved, reopened and ran
table cells in original DMN 1.4, 1.5 and 1.6 files. The conversion preview
exported a separate versioned copy. Of nine original TCK models opened in
Chromium for graphical inspection, 0004-simpletable-U and 0014-loan-comparison
offered graphical views. The other seven retained the original XML in a
read-only view. These are nine graphical checks, independent of the 3,437
worker reads above.

.. list-table:: Checks and examples for open requirements
   :header-rows: 1
   :widths: 22 43 35

   * - Requirement
     - Evidence in these builds
     - Reproduce or check the expected representation
   * - DRG nodes and edges (§6.2, Tables 1–2)
     - The original UNIQUE table in family 0004 opens graphically with its decision, inputs and information-requirement arrows. The large lending model in family 0087 opens as read-only source. Its graphical view is unavailable in this build.
     - Open both original models. For 0087 compare its 218 declared shapes and edges with the DRDs. Inspect the decision, BKM, input, knowledge source, the information, knowledge and authority links, and their permitted endpoints against Table 2.
   * - Decision services, auxiliary artifacts and interchange (§§6.2, 13–14)
     - Imported decisions in 0086 passed both execution cases. The original 0086 file opens as source in Ed. Opening expanded and collapsed services, drawing their divider, and adding annotations, groups or associations still require graphical qualification.
     - Open 0086 and 0087. Check an expanded and a collapsed service against Table 1. Create a group and an annotation with an association and reopen the saved copy. Check labels, bounds, style, edge waypoints and divider against §§14.4–14.5.
   * - Literals, invocations, type definitions and bindings (§7)
     - Ed edits supported literal expressions. Named types and service interfaces have execution gaps. Graphical creation and editing of all named types and bindings remain open.
     - Compare the literal expression after saving. Run Level 2 family 0003 and inspect type and allowed values. Use family 0009 for a BKM invocation and its argument bindings.
   * - Decision tables (§8), S-FEEL (§9)
     - Ed opens the UNIQUE table, edits an output cell and reopens supported models in their original XML version. The pilot checks all seven hit policies. Alternative table orientations, merged cells and annotations have no complete graphical score.
     - Open the PDF and model in Level 2 family 0004. Check orientation and cells against §8.2. Use the 116 Level 2 rows for unary tests, hit policies and results.
   * - Boxed logic, full FEEL and services (§10)
     - Ed preserves neighboring boxed logic in its supported mixed models. The original conditional, filter and iterator models in 1150–1154 opened as source. Direct editing of their inner boxes remains a gap. Native and Ed both executed the 0086 local import.
     - Open 1150–1154 to inspect the boxes specified in §10.2.1. For other boxes use context in 0002, list in 1161, relation in 0014, and function in 0030. Run 0085 to check direct service results.
   * - B-FEEL (§11) and model interchange (§§13–14)
     - The pinned models use FEEL. The published native engine and the Ed worker ran paired FEEL and B-FEEL cases on fresh and restored workflows, covering nulls, exact decimals, fixed-offset times, filters and quantifiers. In both dialects the Ed worker preserved the previous value when a work limit stopped a run. Each case passed on retry with the normal limit.
     - Run the `paired dialect tests <https://github.com/sartography/SpiffWorkflow/blob/89e650bd09729cceb2a7fda0140440c768a30adb/tests/SpiffWorkflow/dmn/DialectTest.py>`_ on each release. In Ed, export and reimport a B-FEEL case, then change its profile to FEEL and verify that Ed rejects it. Round-trip a typed time and timestamp with UTC offsets in a separate case.

See the `pinned TCK models and original expectations <https://github.com/dmn-tck/tck/tree/ce9dbb4fd378cd5e07f38282dd32ad253b22d940/TestCases>`_
for the numbered families. Section 2.1 makes Java, PMML and ONNX function
kinds optional at Level 3. Those integrations are deferred until a user
identifies a use case.

Ed decision tests, diagnostics and pilot
-----------------------------------------

The released case panel imports official decisions, saves and reopens
owner-approved expectations, preserves exact decimals and structured values,
checks matched rules and pins local imports. Its table analysis has a separate
oracle. Five targeted outcomes were observed across two browser scenarios:
gap, overlap, masked rule, duplicate and an inconclusive dynamic expression.
A separate assertion located an invalid FEEL cell. The corpus's execution
count gives no additional diagnostic passes.

Ed's revision comparison identified the changed invoice rule and its workflow
caller. Raising the threshold from $500 to $1,000 changed the $750 case with
unchanged bank details from review to approve. The $750 case with changed bank
details stayed in review. Ed showed the matching rules for both revisions and
kept the owner's original saved expectations.

The technical pilot rehearsed 17 scenarios across seven hit policies and
four COLLECT operators. Ed exercised 60 inputs on each side of the policy
change. The Spiff and Camunda adapters passed 240 fresh and restored checks
using the XML saved by Ed. The policy-owner comparison of DMN and AI-assisted
Python is scheduled for **14 December 2026**. Record approval time, missed
exceptions, the owner's explanation of the previous result and a specific
exchange cost saved, if any. Customer findings and the investment decision
are pending. `Rehearsal and owner worksheet
<https://github.com/sartography/SpiffWorkflow/blob/c5fe64734d7e6fda61d502ba96b894561e67ba96/tests/SpiffWorkflow/dmn/data/policy_pilots/README.md>`_.

Independent authoring exchange, 14–18 December 2026
---------------------------------------------------

Use :download:`the original invoice model <../../tests/SpiffWorkflow/dmn/data/policy_pilots/invoice.dmn>`,
:download:`the original cases <../../tests/SpiffWorkflow/dmn/data/policy_pilots/invoice-before-test.xml>`
and :download:`the revised cases <../../tests/SpiffWorkflow/dmn/data/policy_pilots/invoice-after-test.xml>`.
Both files passed the TCK schema. The original and revised expectations
passed on both the released native engine and the released Ed worker.

#. Open the original in the independent tool. Record product, build and XML
   version. Run the original cases. Both $750 invoices should go to review.
#. Change ``smallInvoice`` from ``< 500`` to ``< 1000`` and export. Open the
   exported XML in Ed. With unchanged bank details the result should become
   approve. With changed bank details it should stay review because
   ``checkBankDetails`` takes priority.
#. Save a copy in Ed, reopen it in the independent tool, and repeat both
   cases. Compare rule order, result priority, labels and input links.
   This original has no diagram coordinates. If the other tool adds layout,
   keep its exported diagram as the visual reference for the return trip.
#. Record the two build identifiers, exported file digests, observed values,
   any lost content and time spent repairing it. Record a missed exchange or a
   declined invitation if the window ends without a result.

No independent author has yet completed this exchange. The scheduled customer
pilot measures the work needed to explain and approve the change. The
independent exchange measures what survives a round trip between tools.

Reproducing the scorecard
-------------------------

Use the released wheel in an isolated Python environment. Run the scripts by
path from outside the engine checkout so the installed wheel supplies the
engine. The browser command requires Playwright and Chromium. Supply the
unpacked Ed distribution. Each run prints the product version or worker digest.

.. code-block:: console

   $ git clone https://github.com/dmn-tck/tck.git tck
   $ git -C tck checkout ce9dbb4fd378cd5e07f38282dd32ad253b22d940
   $ python -m pip install SpiffWorkflow==3.2.1a1796650615
   $ python "$REF/tck_results.py" tck native.jsonl
   $ python "$REF/tck_results.py" tck ed-inputs.jsonl --ed-inputs
   $ node "$REF/ed_tck.cjs" ed-inputs.jsonl ed.jsonl "$ED_DIST"
   $ python "$REF/tck_matrix.py" tck native.jsonl ed.jsonl regenerated

Set ``REF`` to ``tests/SpiffWorkflow/dmn/reference`` in this checkout and
``ED_DIST`` to the Ed build directory. Install the Node ``playwright``
package where the script can resolve it, or set ``NODE_PATH`` to its
``node_modules`` directory. Set ``CHROME_BIN`` to use an installed Chromium.
Use ``--family 0004-simpletable-U`` on either Python measurement command to
replay a single directory. The matrix command verifies that every original
case occurs exactly once in each full run and in both submitted scoreboards.
