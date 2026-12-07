# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

import json
import unittest
from unittest.mock import patch

from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn.exceptions import WorkflowTaskException
from SpiffWorkflow.dmn.parser.BpmnDmnParser import BpmnDmnParser

from .StandardsDecisionTest import ADAPTERS, DATA, PATH, ready


QUOTE = (DATA / 'boxed_quote.dmn').read_bytes()
EXACT = '0.1234567890123456789012345678901234'
EXPECTED = {'amount': 0.27, 'due': '2026-12-07', 'items': [0.27, None, 0.27],
            'offers': [{'label': 'regular', 'cost': 0.27}, {'label': 'sample', 'cost': 0}]}


def model(expression):
    return f'''<definitions xmlns="https://www.omg.org/spec/DMN/20230324/MODEL/"
      name="Test" namespace="urn:example:box"><decision id="box" name="Box">{expression}</decision></definitions>'''.encode()


def literal(text, attrs=''):
    return f'<literalExpression {attrs}><text>{text}</text></literalExpression>'


def run_box(expression, *, result_format='json', data=None):
    parser = BpmnDmnParser()
    parser.add_dmn_str(model(expression))
    return parser.bind_dmn('box', PATH, result_format=result_format).evaluate(data or {}).value


class BoxedExpressionTest(unittest.TestCase):
    def test_original_types_and_order_in_fresh_and_restored_workflows(self):
        number = {'type': 'number', 'value': '0.27'}
        typed = {'type': 'context', 'value': {
            'amount': number, 'due': {'type': 'date', 'value': '2026-12-07'},
            'items': {'type': 'list', 'value': [number, {'type': 'null', 'value': None}, number]},
            'offers': {'type': 'list', 'value': [
                {'type': 'context', 'value': {'label': {'type': 'string', 'value': 'regular'}, 'cost': number}},
                {'type': 'context', 'value': {'label': {'type': 'string', 'value': 'sample'}, 'cost': {'type': 'number', 'value': '0'}}},
            ]},
        }}
        for adapter in ADAPTERS:
            for fmt, expected in [('json', EXPECTED), ('typed', typed)]:
                with self.subTest(adapter=adapter[0].__name__, result_format=fmt):
                    workflow, codec, task_id = ready(adapter, QUOTE, decision_id='quote', result_format=fmt)
                    saved = json.loads(codec.serialize_json(workflow))
                    record = saved['spec']['task_specs'][task_id]
                    self.assertEqual(record.get('dmn_result_format'), None if fmt == 'json' else 'typed')
                    self.assertEqual(len(saved['spec']['dmn_models']), 1)
                    for run in (workflow, codec.from_dict(saved)):
                        with patch.object(run.script_engine, 'evaluate', side_effect=AssertionError('Python called')):
                            run.get_next_task(state=TaskState.READY).run()
                        run.do_engine_steps()
                        self.assertEqual(run.data['decision'], {'scores': expected, 'keep': 7})
                        self.assertEqual(codec.deserialize_json(codec.serialize_json(run)).data['decision']['scores'], expected)

    def test_scoped_entries_and_optional_final_result(self):
        # Equivalent boxed form of the pinned TCK 0057-feel-context decision003.
        entries = ('<contextEntry><variable name="a"/>' + literal('1 + 2') + '</contextEntry>'
                   '<contextEntry><variable name="b"/>' + literal('a + 3') + '</contextEntry>')
        self.assertEqual(run_box('<context>' + entries + '</context>', data={'a': 90}), {'a': 3, 'b': 6})
        nested = '<context><contextEntry><variable name="a"/>' + literal('b + 4') + '</contextEntry></context>'
        self.assertEqual(run_box('<context>' + entries + '<contextEntry>' + nested + '</contextEntry></context>'), {'a': 10})
        self.assertEqual(run_box('<context/>'), {})
        self.assertEqual(run_box('<list/>'), [])
        self.assertEqual(run_box('<relation><column name="rate"/></relation>'), [])

    def test_local_names_and_context_paths_with_spaces(self):
        entries = ('<contextEntry><variable name="unit"/>' + literal('100') + '</contextEntry>'
                   '<contextEntry><variable name="unit price"/>' + literal('2') + '</contextEntry>'
                   '<contextEntry><variable name="offer"/><context><contextEntry><variable name="line total"/>'
                   + literal('unit price * 3') + '</contextEntry></context></contextEntry>'
                   '<contextEntry>' + literal('offer.line total = 6 and unit = 100') + '</contextEntry>')
        self.assertIs(run_box('<context>' + entries + '</context>'), True)

    def test_precision_is_an_explicit_binding_option(self):
        with self.assertRaisesRegex(ValueError, 'precision'):
            run_box(literal(EXACT))
        self.assertEqual(run_box(literal('0.27')), 0.27)
        self.assertEqual(run_box(literal(EXACT), result_format='typed'), {'type': 'number', 'value': EXACT})
        self.assertEqual(run_box(literal('date("2026-12-07")'), result_format='typed'), {'type': 'date', 'value': '2026-12-07'})
        self.assertEqual(run_box(literal('"2026-12-07"'), result_format='typed'), {'type': 'string', 'value': '2026-12-07'})
        with self.assertRaisesRegex(ValueError, 'result format'):
            run_box(literal('2'), result_format='unknown')
        interval = run_box(literal('[1..2)'), result_format='typed')
        self.assertEqual(interval, {'type': 'range', 'value': {
            'low': {'type': 'number', 'value': '1'}, 'high': {'type': 'number', 'value': '2'},
            'closed_low': True, 'closed_high': False}})
        with self.assertRaisesRegex(ValueError, 'range cannot be written'):
            run_box(literal('[1..2)'))
        for adapter in ADAPTERS:
            wf, codec, task_id = ready(adapter, model(literal(EXACT)), decision_id='box')
            saved = json.loads(codec.serialize_json(wf))
            for run in (wf, codec.from_dict(json.loads(json.dumps(saved)))):
                task = run.get_next_task(state=TaskState.READY)
                with self.assertRaisesRegex(WorkflowTaskException, 'precision'):
                    task.run()
                self.assertEqual(task.data['decision']['scores'], [6])
            saved['spec']['task_specs'][task_id]['dmn_result_format'] = 'unknown'
            with self.assertRaisesRegex(ValueError, 'result format'):
                codec.from_dict(saved)

    def test_rejects_invalid_scope_shape_type_and_language(self):
        first = '<contextEntry><variable name="a"/>' + literal('1') + '</contextEntry>'
        final = '<contextEntry>' + literal('1') + '</contextEntry>'
        for box, error in (
                ('<context>' + first + first + '</context>', 'distinct'),
                ('<context>' + final + first + '</context>', 'final'),
                ('<context>' + first.replace('>1<', '>later<') + '</context>', 'information requirement'),
                ('<relation><column name="c"/><column name="c"/></relation>', 'distinct'),
                ('<relation><column name="c"/><row/></relation>', 'one relation cell'),
                ('<relation><column name="c" typeRef="number"/><row>' + literal('"x"') + '</row></relation>', 'type'),
                (literal('1', 'expressionLanguage="python"'), 'Expected FEEL'),
                (literal('1', 'typeRef="unknown"'), 'Unsupported boxed expression type'),
                ('<invocation/>', 'Expected one expression in invocation'),
                ('<list>' * 34 + literal('1') + '</list>' * 34, 'nesting limit'),
                ('<list>' + literal('1') * 1024 + '</list>', 'size limit')):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                run_box(box, data={'later': 99})

    def test_nested_intermediate_result_stays_typed_until_the_root_finishes(self):
        xml = QUOTE.replace(b'>0.09</text>', f'>{EXACT}</text>'.encode()).replace(b'3 * Unit', b'Unit = ' + EXACT.encode())
        xml = xml.replace(b'name="amount" typeRef="number"', b'name="amount" typeRef="boolean"')
        xml = xml.replace(b'name="cost" typeRef="number"', b'name="cost"')
        parser = BpmnDmnParser()
        parser.add_dmn_str(xml)
        self.assertIs(parser.bind_dmn('quote', PATH).evaluate({}).value['amount'], True)
