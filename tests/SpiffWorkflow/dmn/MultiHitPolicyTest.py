# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

import unittest
from unittest.mock import patch

from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn.exceptions import WorkflowTaskException

from .DecisionGraphTest import GRAPH, load
from .SingleHitPolicyTest import table
from .StandardsDecisionTest import ADAPTERS, XML, bind, compound_table, ready
from .reference.policy_cases import fee_models, same_value


def aggregate(operator, source=XML):
    return source.replace(b'hitPolicy="COLLECT"', f'hitPolicy="COLLECT" aggregation="{operator}"'.encode())


class MultiHitPolicyTest(unittest.TestCase):
    def test_order_and_rule_ids_follow_the_file(self):
        original = table('RULE ORDER', source=compound_table())
        reversed_rows = table('RULE ORDER', source=compound_table(), reverse=True)
        forward = bind(original).evaluate({'rating': 4})
        backward = bind(reversed_rows).evaluate({'rating': 4})
        self.assertEqual(forward.rule_ids, ('low', 'high', 'anotherHigh'))
        self.assertEqual(backward.rule_ids, forward.rule_ids[::-1])
        self.assertEqual(backward.value, forward.value[::-1])

    def test_new_and_restored_adapters_replace_seeded_data(self):
        for model in fee_models():
            for case in model['cases']:
                for adapter in ADAPTERS:
                    with self.subTest(adapter=adapter[0].__name__, case=case['name']):
                        workflow, codec, _ = ready(adapter, model['xml'].encode(), decision_id=model['decision'])
                        workflow.get_next_task(state=TaskState.READY).set_data(**case['input'])
                        for run in (workflow, codec.deserialize_json(codec.serialize_json(workflow))):
                            with patch.object(run.script_engine, 'evaluate', side_effect=AssertionError('Python called')):
                                run.do_engine_steps()
                            destination = run.data['decision']
                            self.assertTrue(same_value(destination['scores'], case['expected'], model.get('unordered')),
                                            (destination, case))
                            self.assertEqual((destination['keep'], run.data['score']), (7, [6]))

    def test_aggregate_requires_one_output_and_collect(self):
        for op in ('SUM', 'COUNT'):
            with self.subTest(op=op):
                with self.assertRaisesRegex(ValueError, 'requires one output column'):
                    bind(aggregate(op, compound_table()))
                with self.assertRaisesRegex(ValueError, 'unsupported standards hit policy RULE ORDER'):
                    bind(aggregate(op).replace(b'COLLECT', b'RULE ORDER'))

    def test_aggregates_evaluate_typed_outputs_and_preserve_decimal_precision(self):
        for op, expected in (('SUM', None), ('COUNT', 2)):
            xml = aggregate(op).replace(b'>9</text>', b'>null</text>')
            self.assertEqual(bind(xml).evaluate({'rating': 4}), (expected, ('low', 'high')))
            with self.assertRaisesRegex(ValueError, 'type'):
                bind(aggregate(op).replace(b'>9</text>', b'>"nine"</text>')).evaluate({'rating': 4})
        xml = aggregate('SUM').replace(b'>2</text>', b'>0.1</text>').replace(b'>9</text>', b'>0.2</text>')
        self.assertEqual(bind(xml).evaluate({'rating': 4}).value, 0.3)
        too_precise = xml.replace(b'>0.2<', b'>1 / 3<')
        for adapter in ADAPTERS:
            workflow, codec, _ = ready(adapter, too_precise)
            for run in (workflow, codec.deserialize_json(codec.serialize_json(workflow))):
                task = run.get_next_task(state=TaskState.READY)
                with self.assertRaisesRegex(WorkflowTaskException, 'precision'):
                    task.run()
                self.assertEqual(task.data['decision'], {'scores': [6], 'keep': 7})

    def test_a_dependent_decision_can_use_the_aggregate_as_a_number(self):
        source = GRAPH.replace(b'COLLECT', b'FIRST').replace(b'<outputEntry><text>Base<', b'<outputEntry><text>Base + 1<')
        for op, expected in (('COUNT', 2), ('SUM', 5)):
            prefix, base = source.split(b'<decision id="base"')
            base = base.replace(b'hitPolicy="FIRST"', f'hitPolicy="COLLECT" aggregation="{op}"'.encode())
            graph = load(prefix + b'<decision id="base"' + base)
            result = graph.bind_dmn('scores', ('result',)).evaluate({'rating': 4})
            self.assertEqual(result.value, {'left': expected, 'right': expected})
