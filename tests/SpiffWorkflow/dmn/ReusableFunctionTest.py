# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

import unittest
from unittest.mock import patch

from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn.exceptions import WorkflowTaskException
from SpiffWorkflow.dmn.engine.feel import MAX_CALL_DEPTH

from .BoxedExpressionTest import literal, run_box
from .DecisionGraphTest import load
from .StandardsDecisionTest import ADAPTERS, DATA, PATH, ready


PRICING = (DATA / 'reusable_fee.dmn').read_bytes()


class ReusableFunctionTest(unittest.TestCase):
    def test_two_decisions_call_the_same_function_on_both_adapters(self):
        for adapter in ADAPTERS:
            for amounts, expected in (([4, -2, 0, 4, 3], [12, 0, 12, 9]), ([], [])):
                with self.subTest(adapter=adapter[0].__name__, amounts=amounts):
                    workflow, codec, _ = ready(adapter, PRICING, decision_id='quote')
                    task = workflow.get_next_task(state=TaskState.READY)
                    task.set_data(Amounts=amounts, amount=90, rate=11)
                    for run in (workflow, codec.deserialize_json(codec.serialize_json(workflow))):
                        with patch.object(run.script_engine, 'evaluate', side_effect=AssertionError('Python called')):
                            run.do_engine_steps()
                        self.assertTrue(run.completed)
                        self.assertEqual(run.data['decision'], {'scores': {'one': 8, 'many': expected}, 'keep': 7})
                        self.assertEqual((run.data['amount'], run.data['rate']), (90, 11))

    def test_bad_arguments_preserve_the_workflow_output(self):
        for call, message in (('Line fee(amount)', 'argument'), ('Line fee(amount, 3, 4)', 'argument'),
                              ('Line fee(amount, "bad")', 'type')):
            xml = PRICING.replace(b'Line fee(amount, 3)', call.encode())
            for adapter in ADAPTERS:
                with self.subTest(call=call, adapter=adapter[0].__name__):
                    wf, codec, _ = ready(adapter, xml, decision_id='quote')
                    wf.get_next_task(state=TaskState.READY).set_data(Amounts=[5])
                    for run in (wf, codec.deserialize_json(codec.serialize_json(wf))):
                        task = run.get_next_task(state=TaskState.READY)
                        with self.assertRaisesRegex(WorkflowTaskException, message):
                            task.run()
                        self.assertEqual(task.data['decision'], {'scores': [6], 'keep': 7})

    def test_boxed_and_literal_functions_capture_their_definition_scope(self):
        def entry(name, expression):
            variable = '<variable name="' + name + '"/>' if name else ''
            return '<contextEntry>' + variable + expression + '</contextEntry>'

        for definition in (
                '<functionDefinition><formalParameter name="x" typeRef="number"/>'
                + literal('x + base') + '</functionDefinition>',
                literal('function(x: number) x + base')):
            # The inner context shadows base. The function keeps the defining value.
            inner = '<context>' + entry('base', literal('90')) + entry(None, literal('fee(x: 3)')) + '</context>'
            context = entry('base', literal('2')) + entry('fee', definition) + entry(None, inner)
            self.assertEqual(run_box('<context>' + context + '</context>'), 5)
        self.assertEqual(run_box(literal('(function() 7)()')), 7)
        self.assertEqual(run_box(literal('(function(f: function) f(3))(function(x) x + 1)')), 4)
        self.assertEqual(run_box(literal('(function(unit price: number, rate) unit price * rate)(rate: 2, unit price: 4)')), 8)
        for fmt in ('json', 'typed'):
            with self.subTest(fmt=fmt), self.assertRaisesRegex(ValueError, 'function cannot be written'):
                run_box(literal('function(x) x'), result_format=fmt)

    def test_knowledge_references_and_arguments_are_scoped_to_the_model(self):
        def decision(xml, key='quote'):
            return load(xml).bind_dmn(key, PATH)

        for xml, message in (
                (PRICING.replace(b'href="#fee"', b'href="#missing"'), 'cannot resolve requiredKnowledge'),
                (PRICING.replace(b'amount * rate', b'amount * Amounts'), 'information requirement'),
                (PRICING.replace(b'<formalParameter name="rate"', b'<formalParameter name="amount"'), 'distinct'),
                (PRICING.replace(b'<encapsulatedLogic>', b'<encapsulatedLogic kind="Java">'), 'Only FEEL'),
                (PRICING.replace(b'<binding><parameter name="rate"/>', b'<binding><parameter name="amount"/>'), 'distinct')):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                decision(xml)
        wrong = PRICING.replace(b'<parameter name="rate"/>', b'<parameter name="other"/>')
        with self.assertRaisesRegex(ValueError, 'argument names'):
            decision(wrong).evaluate({'Amounts': []})
        missing = PRICING.replace(b'<binding><parameter name="rate"/><literalExpression><text>2</text></literalExpression></binding>', b'')
        with self.assertRaisesRegex(ValueError, 'arguments'):
            decision(missing).evaluate({'Amounts': []})
        # The bad, unreachable decision does not prevent binding a supported decision.
        self.assertEqual(decision(wrong, 'batch').evaluate({'Amounts': [2]}).value, [6])

    def test_table_calls_and_restored_bindings_keep_their_model(self):
        first = PRICING.index(b'<invocation>')
        last = PRICING.index(b'</invocation>') + len(b'</invocation>')
        table = (b'<decisionTable hitPolicy="FIRST"><output name="price" typeRef="number"/>'
                 b'<rule><outputEntry><text>Line fee(4, 2)</text></outputEntry></rule></decisionTable>')
        original = PRICING[:first] + table + PRICING[last:]
        edited = original.replace(b'amount * rate', b'amount + rate')
        self.assertEqual(load(edited).bind_dmn('single', PATH).evaluate({}).value, 6)
        for adapter in ADAPTERS:
            with self.subTest(adapter=adapter[0].__name__):
                wf, codec, _ = ready(adapter, original, decision_id='single')
                restored = codec.deserialize_json(codec.serialize_json(wf))
                restored.do_engine_steps()
                self.assertEqual(restored.data['decision']['scores'], 8)

    def test_lazy_conditionals_and_filter_item_scope(self):
        def part(name, text):
            return f'<{name}>' + literal(text) + f'</{name}>'
        self.assertEqual(run_box('<conditional>' + part('if', 'true') + part('then', '4') +
                                 part('else', '(function(x) x)()') + '</conditional>'), 4)
        with self.assertRaisesRegex(ValueError, 'boolean condition'):
            run_box('<conditional>' + part('if', '"string"') + part('then', '4') + part('else', '5') + '</conditional>')
        def box(data, predicate):
            return '<filter>' + part('in', data) + part('match', predicate) + '</filter>'
        self.assertEqual(run_box(box('4', 'item > 2')), [4])
        self.assertEqual(run_box(box('[]', '"unused"')), [])
        with self.assertRaisesRegex(ValueError, 'boolean match'):
            run_box(box('[1,2]', 'if item = 1 then true else "invalid"'))
        xml = PRICING.replace(b'item >= 0', b'unit price > 2 and item = "keep"').replace(
            b'<text>amount = 0</text>', b'<text>false</text>').replace(b'Line fee(amount, 3)', b'Line fee(amount.unit price, 3)')
        rows = [{'unit price': 4, 'item': 'keep'}, {'unit price': 4, 'item': 'skip'}, {'unit price': 2, 'item': 'keep'}]
        self.assertEqual(load(xml).bind_dmn('batch', PATH).evaluate({'Amounts': rows}).value, [12])

    def test_nested_knowledge_models_share_call_depth_and_work_limits(self):
        def chain(count):
            parts = []
            for i in range(count):
                call = f'f{i+1}(x)' if i + 1 < count else 'x + 1'
                required = f'<knowledgeRequirement><requiredKnowledge href="#f{i+1}"/></knowledgeRequirement>' if i + 1 < count else ''
                parts.append(f'<businessKnowledgeModel id="f{i}" name="f{i}"><encapsulatedLogic>'
                             '<formalParameter name="x"/>' + literal(call) + '</encapsulatedLogic>' +
                             required + '</businessKnowledgeModel>')
            return ''.join(parts).encode()

        def nested(count):
            return PRICING.replace(b'</definitions>', chain(count) + b'</definitions>').replace(
                b'</encapsulatedLogic>', b'</encapsulatedLogic><knowledgeRequirement><requiredKnowledge href="#f0"/></knowledgeRequirement>', 1
            ).replace(b'amount * rate', b'f0(amount) * rate')
        self.assertEqual(load(nested(MAX_CALL_DEPTH - 1)).bind_dmn('single', PATH).evaluate({}).value, 10)
        with self.assertRaisesRegex(ValueError, 'call depth'):
            load(nested(MAX_CALL_DEPTH)).bind_dmn('single', PATH).evaluate({})
        cycle = nested(2).replace(b'<text>x + 1</text></literalExpression></encapsulatedLogic>',
            b'<text>x + 1</text></literalExpression></encapsulatedLogic><knowledgeRequirement><requiredKnowledge href="#f0"/></knowledgeRequirement>')
        with self.assertRaisesRegex(ValueError, 'cycle'):
            load(cycle).bind_dmn('quote', PATH)
        with patch('SpiffWorkflow.dmn.engine.standards._WORK_LIMIT', 250):
            model = load(PRICING).bind_dmn('quote', PATH)
            self.assertEqual(model.evaluate({'Amounts': [2]}).value, {'one': 8, 'many': [6]})
            with self.assertRaisesRegex(ValueError, 'work limit'):
                model.evaluate({'Amounts': [2] * 30})
            self.assertEqual(model.evaluate({'Amounts': []}).value, {'one': 8, 'many': []})
