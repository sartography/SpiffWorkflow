Run DMN decisions from BPMN
===========================

A BPMN Business Rule Task can call a decision from a DMN model. In the
standards profile, the host approves the model and binds the decision ID to a
workflow output path. The task evaluates the model with the supported FEEL or
B-FEEL dialect and writes the result to that path. Existing trusted Python
decision tables use the legacy profile.

Download the `DMN example pack <dmn-examples.zip>`_. It contains the model
files, input cases, expected results, and a runner. Extract it and run the
following commands from the extracted directory. The examples were verified on
Python 3.12 and SpiffWorkflow ``3.2.1a1796650615``.

.. code-block:: console

    python3.12 -m venv .venv
    source .venv/bin/activate
    python -m pip install "SpiffWorkflow==3.2.1a1796650615"
    python run_examples.py all

Each command below runs one section and checks its results. Two invoice models
and the fee matrix use DMN 1.6 XML. The pricing range uses 1.3, and the service
catalog uses 1.5. See :ref:`reading_dmn_source` for the supported input formats
and XML checks. Successful parsing establishes that the document passes the
XML checks. Expression support and execution approval are separate decisions.

Bind a decision to a workflow
-----------------------------

The synthetic invoice examples use the same BPMN Business Rule Task, with its
``calledDecisionId`` set to either ``queue`` or ``invoice``. The workflow
input supplies the decision variables. Bind the matching decision before
requesting the executable process spec. The tuple ``('result',)`` writes to
the top-level ``result`` key. A tuple such as ``('invoice', 'outcome')`` writes
to a nested key.

.. literalinclude:: dmn_example_pack/run_examples.py
    :language: python
    :pyobject: load_workflow

The host is responsible for authorizing the exact model revision. The runner
uses only the models supplied with the pack. In an application, check the
approved digest before binding. For a model reference with an ambiguous
decision ID, use a namespace or logical filename followed by ``#`` and the
decision ID.

.. code-block:: console

    python run_examples.py pilots

* **FIRST** looks at row order. In ``queue.dmn``, lower the missing purchase
  order threshold from over $10,000 to over $5,000. A $7,500 invoice with low
  confidence and a missing purchase order moves from ``Data quality`` to
  ``AP approval``. Both rows match after the edit. The AP row comes first.
* **PRIORITY** looks at the declared output rank. In ``invoice.dmn``, raise the
  automatic approval limit from under $500 to under $1,000. A $750 invoice
  moves from ``review`` to ``approve`` when bank details are unchanged. If
  bank details changed, the result stays ``review`` because that outcome ranks
  above ``approve``.

For each threshold example, the runner edits one input cell in memory and
compares both revisions with the cases in ``data/policy_pilots/cases.json``.
To inspect the change in an editor, save a copy with the edited cell, then
authorize and run that revision.

To test rule order, start again with the original ``queue.dmn``. Enter a
$12,500 invoice with a missing purchase order and low confidence. Both rows
match. With the purchase order row first, ``FIRST`` returns ``AP approval``.
Move the low confidence row above it and run the same invoice. The result
becomes ``Data quality``. Switch the hit policy to ``UNIQUE`` and run it again.
The runner initializes the result field to ``previous`` for this check.
The overlap raises an error and leaves that value in place.

Compare hit policies and COLLECT aggregates
-------------------------------------------

.. code-block:: console

    python run_examples.py policies

All three rows in ``fees.dmn`` match an input of three units. Their fees in
row order are 20, 10, and 20. The output values rank 30, 20, and 10 in that
order. The runner changes the middle fee to 30 and tests both revisions.

.. list-table::
    :header-rows: 1
    :widths: 26 37 37

    * - Hit policy
      - Original fee of 10
      - Edited fee of 30
    * - UNIQUE
      - Overlap error
      - Overlap error
    * - FIRST
      - ``20``
      - ``20``
    * - ANY
      - Conflicting output error
      - Conflicting output error
    * - PRIORITY
      - ``20``
      - ``30``
    * - RULE ORDER
      - ``[20, 10, 20]``
      - ``[20, 30, 20]``
    * - OUTPUT ORDER
      - ``[20, 20, 10]``
      - ``[30, 20, 20]``
    * - COLLECT
      - Two 20s and one 10
      - Two 20s and one 30
    * - COLLECT SUM
      - ``50``
      - ``70``
    * - COLLECT COUNT
      - ``3``
      - ``3``
    * - COLLECT MIN
      - ``10``
      - ``20``
    * - COLLECT MAX
      - ``20``
      - ``30``

To test output priority, use the original fees and enter three units. With
``OUTPUT ORDER`` and the declared output values ``30, 20, 10``, the result is
``[20, 20, 10]``. Change only the declared list to ``30, 10, 20``. The result
becomes ``[10, 20, 20]``. Two rows return 20, so the list contains it twice.
Switch to ``RULE ORDER`` with those same rows and the result is ``[20, 10, 20]``.

Plain COLLECT keeps duplicates and has no specified output order. At two
units, two equal rows match, so ANY returns one ``20``. At zero units the
table has no matching rule or default and each variant returns JSON
``null``. The tied desk example uses a numeric rank and a text name.
Equal ranks use row order. An unranked priority value or a nonnumeric SUM
output raises an error and leaves the previous workflow result in place.

Evaluate decisions, boxed values, and functions
-----------------------------------------------

.. code-block:: console

    python run_examples.py expressions

In ``reusable_fee.dmn``, ``Quote`` depends on ``Single`` and ``Batch``.
Both call the business knowledge model ``Line fee``. A boxed invocation
supplies the amount and rate for ``Single``. A boxed filter drops negative
amounts from ``Batch``, and a boxed iteration computes each remaining fee.
``Quote`` returns a boxed context. With ``Amounts = [4, -2, 0, 4, 3]``,
the result is ``{"one": 8, "many": [12, 0, 12, 9]}``. An empty input list
gives ``{"one": 8, "many": []}``.

The bounded FEEL pricing example uses a date range and decimal arithmetic.
Three units at 0.10 cost ``[0.27]`` on the first discount day and ``[0.3]``
after the discount ends. Its COLLECT table returns a list even when one row
matches. The paired null check declares the dialect in the XML. The same
``not(null)`` expression returns ``null`` in FEEL and ``false`` in
B-FEEL on the tested build.

Call a named service with local imports
---------------------------------------

.. code-block:: console

    python run_examples.py service

``Quote service`` takes the numeric input ``Units`` and declares ``Total``
and ``Due`` as its public outputs. It uses the internal ``Net`` decision
and reads rates from two imported local models. The example approval catalog
maps each namespace to a logical filename, version, and SHA-256 digest.
The host supplies those local files and the catalog explicitly. The service
does not fetch a model from the network.

For ``{"Units": 3}``, expect the typed number ``0.31`` for ``Total`` and
the date ``2026-12-14`` for ``Due``. The typed result format preserves the
decimal as text and tags the date separately. ``{"Units": "3"}`` raises a
type error. The runner calls the same approved service from a BPMN Business
Rule Task using ``urn:example:pricing#quoteService`` and checks that it writes
the same typed outputs to the workflow.

Keep saved workflows on their original model
--------------------------------------------

.. code-block:: console

    python run_examples.py snapshots

The runner pauses the invoice workflow before its Business Rule Task and saves
the workflow as JSON. The saved specification records the standards profile
and the complete original XML. It then runs the edited model in a fresh
workflow and gets ``approve``. A fresh serializer restores the paused
workflow directly from its JSON and gets the original ``review`` result.
The restore uses the embedded revision and requires no current model files.
See :doc:`serialization` for the workflow serializer.

The same command runs a trusted legacy Python decision and restores a
historical unversioned table in a synthetic paused workflow. Both return
``Y`` for ``question = "X"``. The historical table contains the recorded
rules and resumes under the legacy profile. Keep untrusted inputs on the
validated, explicitly bound standards path. Preserve the profile and
definition when restoring saved work.
