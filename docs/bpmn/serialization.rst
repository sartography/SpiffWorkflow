Introduction
============

Given the long-running nature of many workflows, robust serialization capabilities are critical to any kind of
workflow execution library.  We face several problems in serializing workflows:

- workflows may contain arbitrary data whose serialization mechanisms cannot be built into the library itself
- workflows may contain custom tasks and these also cannot be built into the library
- workflows may contain hundreds of tasks, generating very large serializations
- objects contained in the workflow data might also be very large
- the serialized data needs to be stored somewhere and there is no one-size-fits-all way of doing this

In the first section of this document, we'll show how to handle the first problem.

:doc:`custom_task_spec` contains an example of handling the second problem.

In the second section of this document, we'll discuss some of the ways the remaining problems might be alleviated
though creative use of the serializer's capabilities.

.. _serializing_custom_objects:

Serializing Custom Objects
==========================

In :doc:`script_engine`, we add some custom methods and objects to our scripting environment.  We create a simple
class (a :code:`namedtuple`) that holds the product information for each product.

We'd like to be able to save and restore our custom object.  This code lives in :app:`spiff/product_info.py`.

.. code:: python

    ProductInfo = namedtuple('ProductInfo', ['color', 'size', 'style', 'price'])

    def product_info_to_dict(obj):
        return {
            'color': obj.color,
            'size': obj.size,
            'style': obj.style,
            'price': obj.price,
        }

    def product_info_from_dict(dct):
        return ProductInfo(**dct)

And in :app:`spiff/custom_object.py`:

.. code-block:: python

    from SpiffWorkflow.spiff.serializer.config import SPIFF_CONFIG
    from ..serializer.file import FileSerializer

    registry = FileSerializer.configure(SPIFF_CONFIG)
    registry.register(ProductInfo, product_info_to_dict, product_info_from_dict)
    serializer = FileSerializer(dirname, registry=registry)

We don't have any custom task specs in this example, so we can use the default serializer configuration for the
module we're using.  We'll use the :app:`spiff/serializer/file/serializer.py` serializer.  This is a very simple
serializer -- it converts the entire workflow to the default JSON format and writes it to disk in a readable
way.

.. note::

    The default :code:`BpmnWorkflowSerializer` has a `serialize_json` method that essentially does the same thing,
    except without formatting the JSON.  We bypass this so we can intercept the JSON-serializable representation
    and write it ourselves to a location of our choosing.

We initialize a :code:`registry` using the serializer; this registry contains the conversions for the objects
used workflow-internally.

Now we can add our custom serialization methods to this registry using the :code:`registry.register` method.  The
arguments here are:

- the class that requires serialization
- a method that creates a dictionary representation of the object
- a method that recreates the object from that representation

Registering an object sets up relationships between the class and the serialization and deserialization methods.

The :code:`register` method assigns a :code:`typename` for the class, and generates partial functions that call the
appropriate methods based on the :code:`typename`, and stores *these* conversion mechanisms.

.. note::

    The supplied :code:`to_dict` and :code:`from_dict` methods must always return and accept dictionaries, even if
    they might have been serialized some other way.

    If you're interested in how this works, the heart of the registry is the
    `DictionaryConverter <https://github.com/sartography/SpiffWorkflow/blob/main/SpiffWorkflow/bpmn/serializer/helpers/dictionary.py>`_.

    The price is a slightly less customizable serialized format; the benefit is that these partial functions can
    replace humongous :code:`if/else` blocks that test for specific classes and attributes.

Saved DMN models
================

Spiff and Camunda Business Rule Tasks use the DMN XML saved with the process definition.
Each process or subprocess specification stores each source document once in ``dmn_models``.
The task stores a ``dmn_model_ref``, the decision namespace and ID, its execution profile,
and its output path. A legacy task merges its named outputs and has a null output path.

New imports validate DMN XML against the local schema. A restore checks the saved XML
for DTDs and external resources and skips schema validation. This lets a workflow resume
with a model that its original host accepted. A missing model, unknown decision or
invalid profile stops the restore. An old, unversioned
``decision_table`` keeps its recorded definition and legacy behavior when saved again.
The experimental table format with ``format_version: 1`` is unsupported.

New FEEL decisions use the profile name ``feel``. The reader also accepts the earlier
name ``standards``. Saving a restored workflow keeps its original profile name.
Before starting new workflows, install a reader that accepts both names. Keep such
a reader available for rollback. It must also support the expressions in each
active workflow, including date literals (``@``) and exponentiation (``**``).

Bind a reviewed decision to a workflow output
---------------------------------------------

At the start of a new run, the host checks the approved revision, task and output path.
Add the approved XML to the parser and bind the decision before calling ``get_spec()``.
For example, this binding writes the result under ``decision.scores``::

    decision = parser.bind_dmn("scores", ("decision", "scores"))

A paused workflow uses the saved definition even if the model or its approval changes.
The same serializer can restore the workflow in a new runtime without project files or
reviewer settings. Trust saved executable definitions as you trust saved Script Tasks.

In the FEEL profile, ``FIRST`` returns the first matching row in table order.
``UNIQUE`` permits one match. If two rows match, the engine reports both rule IDs and
leaves the workflow data intact. A table with no ``hitPolicy`` uses ``UNIQUE``.
``PRIORITY`` returns the match with the highest declared output priority. The first
value in an output column's list has the highest priority. For compound outputs,
compare ranked columns from left to right. Include unranked fields in the result.
For an exact tie, the engine returns the first tied row.
``OUTPUT ORDER`` returns all matching rows in declared priority order. Equal ranks
keep their original row order, including duplicates. Compound outputs use the same
ranked columns as ``PRIORITY``. TCK 0110 tests this interoperability choice.
``ANY`` returns one result when every matching row has equal typed outputs.
Ignore rule annotations for this comparison. On a conflict, the engine reports both rule IDs.

These four policies return a single value for one output column or a dictionary for named
output columns. ``RULE ORDER`` returns all matching rows in table order. Plain ``COLLECT``
returns the same rows in any order. Both keep duplicate rows and the fields of each row together.
A single-output ``COLLECT`` table can use ``SUM`` to add numeric outputs or ``COUNT``
to count matching rows. For outputs 20, 10 and 20, the sum is 50 and the count is 3.
``MIN`` and ``MAX`` select the smallest or largest output. For the same three outputs,
the minimum is 10 and the maximum is 20. Values must have the same comparable FEEL
type (number, string, date, or one kind of duration). A matched null yields null.

When no rule matches, each policy returns the declared default. If any output column
has no default, the result is ``None`` (JSON ``null``).
The task replaces the complete destination in one write. Core callers can use
``decision.evaluate(inputs)`` to obtain the value and matching rule IDs without writing
to a workflow. A host can call ``check_support()`` on a legacy engine before a new run
to reject an unsupported policy or expression language. Legacy ``UNIQUE`` uses the first match.

A DMN file can contain several decisions. Bind the ID of the decision the task calls.
If loaded files share an ID, use ``namespace#id`` in the binding and the task reference.
Use ``filename#id`` if the files also share a namespace. Pass the same filename when
you add a revised file. Call ``bind_dmn()`` again before starting new workflows.

An information requirement can refer to a decision or input in the approved file.
Each decision sees the results of its direct dependencies under their variable names.
A shared decision runs once per call. A collected value remains a list, even when it
contains one item. Only the root decision writes to the workflow. To inspect a model's
decisions, input data, business knowledge models or knowledge sources, call
``parser.get_dmn_model(reference)``. The ``decisions``, ``input_data``,
``business_knowledge`` and ``knowledge_sources`` maps contain the XML elements by ID.

A named decision service accepts its declared input data and input decisions. A supplied
input decision replaces that decision's own logic. Only public output decisions appear
in the result. For example, this binds the service to a Business Rule Task and also
shows how a core caller can invoke it directly::

    for filename, xml in model_files.items():
        parser.add_dmn_str(xml, filename, import_namespaces=catalog)
    parser.bind_dmn_service("urn:example:pricing#quoteService", ("quote",), catalog=catalog)
    outputs = parser.invoke_dmn_service("Quote service", {"Units": 3}, catalog=catalog)

The reviewer supplies a catalog keyed by model namespace. Each entry contains a
logical ``file`` name from ``model_files``, a nonempty ``version`` label and the
``approvedSha256`` of the exact UTF-8 source. Include every transitive imported
namespace. The root can also be listed. Declared aliases qualify imported decisions
and functions in FEEL. A service returns typed values by public output name, such
as ``{"Total": {"type": "number", "value": "0.31"}}``. The task snapshot stores
the original documents, versions, import links and graph digest. A cold restore
uses those documents after the files and catalog have been removed.

The FEEL profile accepts declared input and decision names, dotted context paths,
lists, ranges, comparisons, decimal arithmetic, and the three-valued operators
``and``, ``or`` and ``not()``. For example, ``customer.tier in ["gold", "silver"]``
checks membership. The rule test ``[10..20)`` includes 10 and excludes 20.
A missing context key yields ``null``. A missing required input stops the decision.

Use ``date("2026-12-28") + duration("P7D")`` for a calendar cutoff.
Use ``date and time("2024-02-29T18:00:00+05:30")`` for a timestamp and
``time("18:00:00+05:30")`` for a time of day. The pilot accepts local clock
values, UTC and numeric offsets up to 14 hours, with up to six fractional
digits. Results retain the offset as ISO text. A typed result also identifies
``time`` or ``date and time``. Dates have no time zone. Durations are either
years and months or days and time. The latter supports microseconds.

Calendar functions include ``day of week``, ``day of year``, ``month of year``
and ISO ``week of year``. For example, ``day of year(date(2024, 2, 29))``
returns 60. Use ``date and time(date("2024-02-29"), time("18:00:00"), "+05:30")``
to set the offset on a local clock. Regional time zone identifiers are outside
this fixed-offset subset.

An approved binding uses FEEL by default. To select the DMN 1.6 B-FEEL
pilot, set ``expressionLanguage="https://www.omg.org/spec/DMN/20240513/B-FEEL/"``
on ``definitions`` or a supported literal expression or unary test. A local
declaration overrides the model default. A called function uses its defining
dialect. The saved model and its imported documents retain their declarations.

For example, ``not(null)`` returns null in FEEL and false in B-FEEL.
``sum([1, null, 3])`` returns null in FEEL and 4 in B-FEEL. An invalid
``time()`` conversion returns null in FEEL and midnight UTC in B-FEEL. A
missing context property remains null in both. Both dialects enforce the
same input types, JSON precision checks, work limits and deadline.

Calculations use 34-digit decimal arithmetic. For example, ``0.10 * 3 * 0.90``
produces the JSON number ``0.27``. A result must retain its decimal value when
written as a JSON number. Integers must be in the safe range from ``-(2**53 - 1)``
to ``2**53 - 1``. A conversion error leaves the workflow destination intact.
Intermediate decision values retain their FEEL types until the root decision finishes.

A FEEL decision can also use a literal expression, a boxed context, a list or
a relation. A named context entry can use earlier entries. An unnamed final entry
supplies the result. Otherwise the result contains the named entries. A relation
returns its rows in order, with column names as keys. The four forms can nest and
use inputs and required decisions from the same model.
The bounded evaluator accepts the built-in scalar types, lists and contexts.
A cataloged model can declare or import a named context type with up to 32 built-in,
noncollection fields. A boxed context can include a decision table using its local entries. A boxed expression
can have up to 2,048 XML nodes and 32 levels of nesting below its root.

Two decisions can call the same business knowledge model. Give each decision a
``knowledgeRequirement`` that points to that model. Its FEEL function uses its
formal parameters and its own required knowledge models. A boxed invocation
binds arguments by name. A literal such as ``Line fee(amount, 3)`` binds them in
order. A local ``function(x) x + base`` keeps the value of ``base`` from the
scope where it was defined. A call with a missing or extra argument stops the
decision before it writes the result.

A boxed conditional evaluates the branch selected by its boolean condition.
A boxed filter evaluates a boolean match for each item. A boxed ``for``
expression binds its iterator variable and returns one result per item, in
order. An empty collection returns an empty list. A single value is treated as
a collection of one item. In the ``reusable_fee.dmn`` test model, the same
function returns 8 for the single fee and prices each nonnegative amount in
the batch. For input ``[4, -2, 0, 4, 3]``, the batch returns ``[12, 0, 12, 9]``.

A filter can use a quantified condition such as ``some n in slots satisfies
n > 0``. Boxed ``some`` and ``every`` bind their variable to each item for
the ``satisfies`` condition. On an empty collection, ``some`` returns false
and ``every`` returns true. The predicate, temporal conversions and collection
iterations all use the enclosing decision's work budget.

To keep FEEL types across a JSON boundary, select the result format on the binding::

    decision = parser.bind_dmn("quote", ("review", "quote"), result_format="typed")

Each value then has a ``type`` and a ``value``. For example, the decimal 0.27
becomes ``{"type": "number", "value": "0.27"}``. A date has type ``date`` and
an ISO date string. A context contains a map of typed entries. A list contains
typed items in source order. Plain JSON remains the default. A saved workflow
keeps the selected format on restore.

Expressions and input strings have a 256-character limit. An expression can have
up to 128 tokens. Each table can have up to 1,024 rules, 32 columns and 16,384 rule
cells. A graph can contain up to 128 decisions and business knowledge models in
total. A function call can nest up to 16 levels. Calls and collection items
share the caller's work budget. The whole graph shares a one-second
deadline, a 262,144-unit work limit and a 65,536-unit result limit. Expressions,
input and output data all count toward the work limit. Pass a host callback as
``cancelled=`` to stop evaluation before it writes a result.

Optimizing Serializations
=========================

File Serializer
---------------

Now we'll turn to the customizations we made in the :app:`serializer/file/serializer.py`.

We've extended the :code:`BpmnWorkflowSerializer` to take a directory where we'll write our files, and additionally
we'll impose some structure inside this dictionary.  We'll separate serialized workflow specs from instance data, and
set an output format that we can actually read.

Our engine requires a certain API from our serializer, and that's what the remainder of the methods are.  We won't
go into these method here, as they don't *actually* have much to do with the library.  We made few (the
:app:`spiff/custom_object.py`) or no modifications (the :app:`spiff/file.py`) so there isn't much to discuss.

We call `self.to_dict` and `self.from_dict`, which handle all conversions based on how we've set up the 
:code:`registry`.

.. note::

    We haven't referenced any particular code, as almost all the code here is about managing our directory
    structure and formatting the JSON output appropriately.

The file serializer is actually *not* particularly optimized, but it is simple to understand, while also providing
the evidence that you probably want to do more.  The output here is essentially the what you get by default.  This
useful to be able to easily see in and of itself, and if you examine it, you'll see there would be a lot of
opportunity for splitting the output into its components and handling them separately.

SQLite Serializer
-----------------

We have a second example serializer that stores serializations in a SQLite database in
:app:`serializer/sqlite/serializer.py`.  This might be a slightly more realistic use case of what you want to do,
so we'll discuss this in a little more detail (but it is also a considerably more complex example).

Our database schema actually takes care of much of the work, but since this isn't an SQL tutorial, I'll just refer you
to the file that contains it: :app:`serializer/sqlite/schema.sql`.  Of course, you do not have to interact with the
database directly (or even use a database at all) and some of all of the triggers and views and so forth could be
replaced with Python code (or simplified quite a bit if using a more robust DB).

This is intended to be a somewhat extreme example in order to make it clear that you really aren't bound to
retrieving and storing a gigantic blob, and the logic for dealing with it does not have to be interspersed with the
rest of your code.

In addition to our triggers, we also rely pretty heavily on SQLite adapters.  Between these two things, we hardly
have to worry about the types of objects we get back at all!

From our :code:`execute` method:

.. code-block:: python

    conn = sqlite3.connect(self.dbname, detect_types=sqlite3.PARSE_DECLTYPES|sqlite3.PARSE_COLNAMES)
    conn.execute("pragma foreign_keys=on")
    sqlite3.register_adapter(UUID, lambda v: str(v))
    sqlite3.register_converter("uuid", lambda s: UUID(s.decode('utf-8')))
    sqlite3.register_adapter(dict, lambda v: json.dumps(v))
    sqlite3.register_converter("json", lambda s: json.loads(s))

We use :code:`UUID` for spec and instance IDs and store all our workflow data as JSON.  Our serializer guarantees
that its output will be JSON-serializable, so when we store it, we can just drop its output right into the DB, and
feed the DB output back into the serializer.

To help this process along, we've customized a few of the default conversions for our specs.

.. code-block:: python

    class WorkflowConverter(BpmnWorkflowConverter):

        def to_dict(self, workflow):
            dct = super(BpmnWorkflowConverter, self).to_dict(workflow)
            dct['bpmn_events'] = self.registry.convert(workflow.bpmn_events)
            dct['subprocesses'] = {}
            dct['tasks'] = list(dct['tasks'].values())
            return dct

    class SubworkflowConverter(BpmnSubWorkflowConverter):

        def to_dict(self, workflow):
            dct = super().to_dict(workflow)
            dct['tasks'] = list(dct['tasks'].values())
            return dct

    class WorkflowSpecConverter(BpmnProcessSpecConverter):

        def to_dict(self, spec):
            dct = super().to_dict(spec)
            dct['task_specs'] = list(dct['task_specs'].values())
            return dct

We aren't making extensive customizations here, mainly just switching some dictionaries to lists; this is because we
store these items in separate tables, so it's convenient to get an output that can be passed directly to an
:code:`insert` statement.

When we configure our engine, we update the serializer configuration to use these classes (this code is from
:app:`spiff/sqlite.py`:

.. code-block:: python

    from SpiffWorkflow.spiff.serializer import DEFAULT_CONFIG
    from ..serializer.sqlite import (
        SqliteSerializer,
        WorkflowConverter,
        SubworkflowConverter,
        WorkflowSpecConverter
    )

    DEFAULT_CONFIG[BpmnWorkflow] = WorkflowConverter
    DEFAULT_CONFIG[BpmnSubWorkflow] = SubworkflowConverter
    DEFAULT_CONFIG[BpmnProcessSpec] = WorkflowSpecConverter

    dbname = 'spiff.db'

    with sqlite3.connect(dbname) as db:
        SqliteSerializer.initialize(db)

    registry = SqliteSerializer.configure(DEFAULT_CONFIG)
    serializer = SqliteSerializer(dbname, registry=registry)

Finally, let's look at two of the methods we've implemented for the API required by our engine:

.. code-block:: python

    def _create_workflow(self, cursor, workflow, spec_id):
        dct = super().to_dict(workflow)
        wf_id = uuid4()
        stmt = "insert into workflow (id, workflow_spec_id, serialization) values (?, ?, ?)"
        cursor.execute(stmt, (wf_id, spec_id, dct))
        if len(workflow.subprocesses) > 0:
            cursor.execute("select serialization->>'name', descendant from spec_dependency where root=?", (spec_id, ))
            dependencies = dict((name, id) for name, id in cursor)
            for sp_id, sp in workflow.subprocesses.items():
                cursor.execute(stmt, (sp_id, dependencies[sp.spec.name], self.to_dict(sp)))
        return wf_id

    def _get_workflow(self, cursor, wf_id, include_dependencies):
        cursor.execute("select workflow_spec_id, serialization as 'serialization [json]' from workflow where id=?", (wf_id, ))
        row = cursor.fetchone()
        spec_id, workflow = row[0], self.from_dict(row[1])
        if include_dependencies:
            workflow.subprocess_specs = self._get_subprocess_specs(cursor, spec_id)
            cursor.execute(
                "select descendant as 'id [uuid]', serialization as 'serialization [json]' from workflow_dependency where root=? order by depth",
                (wf_id, )
            )
            for sp_id, sp in cursor:
                task = workflow.get_task_from_id(sp_id)
                workflow.subprocesses[sp_id] = self.from_dict(sp, task=task, top_workflow=workflow)
        return workflow

We store subprocesses in the same table as top level processes because they are essentially the same thing.
We maintain a table that stores the parent/child relationships in a separate spec dependency table.  While we don't do
this currently, we could modify our queries to ignore subprocesses that have been completed when we retrieve a workflow:
they could potentially contain many tasks that will never be revisited.  Or, conversely, we could limit what we restore
to subprocesses that had :code:`READY` tasks to avoid loading something that is waiting for a timer that will fire in
two weeks.

We did not show the code for serializing workflow specs, but it is similar -- all specs, whether top-level or for
subprocesses and call activities live in one table, with a second that keeps track of dependencies between them.  This
would make it possible to wait to load a spec until the task it was associated with needed to be executed.

We also maintain task data separately from information about workflow state; so while we're not doing this now, it provides
the potential to selectively retrieve it -- for example, it could be omitted from :code:`COMPLETED` tasks.

What I aim to get across here is that there are quite a few possiblities for customizing how your application serializes
its workflows -- you're not limited to a giant JSON blob that you get by default.


Serialization Versions
======================

As we make changes to Spiff, we may change the serialization format.  For example, in 1.2.1, we changed
how subprocesses were handled interally in BPMN workflows and updated how they are serialized and we upraded the
serializer version to 1.1.

Since workflows can contain arbitrary data, and even SpiffWorkflow's internal classes are designed to be customized in ways
that might require special serialization and deserialization, it is possible to override the default version number, to
provide users with a way of tracking their own changes.

If you have not provided a custom version number, SpiffWorkflow will attempt to migrate your workflows from one version
to the next if they were serialized in an earlier format.

If you've overridden the serializer version, you may need to incorporate our serialization changes with
your own.  You can find our migrations in
`SpiffWorkflow/bpmn/serilaizer/migrations <https://github.com/sartography/SpiffWorkflow/tree/main/SpiffWorkflow/bpmn/serializer/migration>`_

These are broken up into functions that handle each individual change, which will hopefully make it easier to incoporate them
into your upgrade process, and also provides some documentation on what has changed.
