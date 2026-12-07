# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

from copy import deepcopy
from unittest.mock import patch
from xml.sax.saxutils import escape

from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn.exceptions import WorkflowTaskException

from .DecisionGraphTest import GRAPH, load
from .reference import feel_cases
from .StandardsDecisionTest import ADAPTERS, DATA, XML, bind, ready


def with_output(expression):
    return (XML.replace(b'name="score" typeRef="number"', b'name="score"')
            .replace(b'<text>9</text>', f'<text>{escape(expression)}</text>'.encode()))


class BoundedFeelTest(feel_cases.BoundedFeelCases):

    def test_decimal_results_and_intermediate_precision(self):
        for expression, expected in (
                ('0.1 + 0.2', 0.3), ('1 + 2 * 3', 7), ('(1 + 2) * 3', 9),
                ('(1.000000000000000000001 - 1) * 1000000000000000000000', 1),
                ('1 / 0', None), ('1.01 in (1..2]', True),
                ('false or null', None), ('not(false or true)', False)):
            with self.subTest(expression=expression):
                self.assertEqual(bind(with_output(expression)).evaluate({'rating': 4}).value, [2, expected])

    def test_decimal_between_dependent_decisions(self):
        xml = (GRAPH.replace(b'hitPolicy="COLLECT"', b'hitPolicy="FIRST"')
               .replace(b'<outputEntry><text>rating<', b'<outputEntry><text>1.000000000000000000001<')
               .replace(b'<outputEntry><text>Base<', b'<outputEntry><text>(Base - 1) * 1000000000000000000000<'))
        model = load(xml)
        inputs = {'rating': 4}
        self.assertEqual(model.bind_dmn('scores', ('result',)).evaluate(inputs).value, {'left': 1, 'right': 1})
        with self.assertRaisesRegex(ValueError, 'precision'):
            model.bind_dmn('base', ('result',)).evaluate(inputs)

    def test_dates_and_durations_at_calendar_boundaries(self):
        for expression, expected in (
                ('date("2024-01-31") + duration("P1M")', '2024-02-29'),
                ('date("2024-03-01") - duration("PT1H")', '2024-02-29'),
                ('date("2024-03-01") - date("2024-02-28")', 'P2D'),
                ('duration("P1Y") - duration("P13M")', '-P1M'),
                ('duration("PT0.1S") + duration("PT0.02S")', 'PT0.12S'),
                ('date("2025-02-29")', None)):
            with self.subTest(expression=expression):
                self.assertEqual(bind(with_output(expression)).evaluate({'rating': 4}).value, [2, expected])

    def test_declared_inputs_and_data_limits(self):
        routing = (DATA / 'bounded_feel/routing.dmn').read_bytes().replace(b'<decision id="routing"', b'<decision id="scores"')
        with self.assertRaisesRegex(ValueError, 'requirement.*unlisted'):
            bind(routing.replace(b'customer.tier in', b'unlisted.tier in'))
        decision = bind(routing)
        inputs = {'score': 12, 'customer': {}, 'verified': True}
        self.assertEqual(decision.evaluate(inputs).value, ['standard'])
        del inputs['verified']
        with self.assertRaisesRegex(ValueError, "missing required input 'verified'"):
            decision.evaluate(inputs)
        inputs['verified'] = True
        for _ in range(34):
            inputs['customer'] = {'child': inputs['customer']}
        with self.assertRaisesRegex(ValueError, 'nesting limit'):
            decision.evaluate(inputs)
        with self.assertRaisesRegex(ValueError, 'token limit'):
            bind(with_output('+'.join(['1'] * 66)))

    def test_precision_error_preserves_workflow_data_after_restore(self):
        xml = with_output('0.1234567890123456789012345678901234')
        for adapter in ADAPTERS:
            with self.subTest(adapter=adapter[0].__name__):
                wf, codec, _ = ready(adapter, xml)
                for execution in (wf, codec.deserialize_json(codec.serialize_json(wf))):
                    task = execution.get_next_task(state=TaskState.READY)
                    before = deepcopy(task.data)
                    with self.assertRaisesRegex(WorkflowTaskException, 'precision'):
                        task.run()
                    self.assertEqual(task.data, before)

    def test_pricing_writes_a_json_number_before_and_after_restore(self):
        xml = (DATA / 'bounded_feel/pricing.dmn').read_bytes().replace(b'<decision id="pricing"', b'<decision id="scores"')
        for adapter in ADAPTERS:
            with self.subTest(adapter=adapter[0].__name__):
                wf, codec, _ = ready(adapter, xml)
                wf.get_next_task(state=TaskState.READY).set_data(orderDate='2026-12-28', unitPrice=0.1, quantity=3)
                for execution in (wf, codec.deserialize_json(codec.serialize_json(wf))):
                    with patch.object(execution.script_engine, 'evaluate', side_effect=AssertionError('Python called')):
                        execution.do_engine_steps()
                    saved = codec.deserialize_json(codec.serialize_json(execution))
                    self.assertTrue(saved.completed)
                    self.assertEqual(saved.data['decision'], {'scores': [0.27], 'keep': 7})
