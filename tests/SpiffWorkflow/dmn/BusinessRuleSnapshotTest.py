# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

import json
import unittest
from pathlib import Path

from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn import BpmnWorkflow
from tests.SpiffWorkflow.camunda import BaseTestCase as camunda
from tests.SpiffWorkflow.spiff import BaseTestCase as spiff


class BusinessRuleSnapshotTest(unittest.TestCase):

    def test_resume_spiff_decision(self):
        self._replay(spiff, 'spiff', ('business_rule_task.bpmn', 'Process_bd2e724', 'business_rules.dmn'),
                     'Activity_0diq2z1', {}, {'question': 'X', 'answer': 'Y'}, 'decision_1')

    def test_resume_camunda_decision(self):
        self._replay(camunda, 'camunda', ('ExclusiveGatewayIfElseAndDecision.bpmn', 'Process_1',
                                          'test_integer_decision.dmn'),
                     'TaskDecision', {'x': 3}, {'x': 3, 'y': 'A'}, 'IntegerDecisionStringOutputTable')

    def _replay(self, adapter, dialect, sources, task_id, inputs, expected, decision_id):
        case = adapter.BaseTestCase()
        workflow = BpmnWorkflow(*case.load_workflow_spec(*sources))
        decision = workflow.spec.task_specs[task_id]
        if dialect == 'spiff':
            decision.prescript = 'before = question'
            decision.postscript = 'after = answer'
            expected = dict(expected, before='X', after='Y')
        workflow.get_next_task(state=TaskState.READY).set_data(**inputs)
        while (task := workflow.get_next_task(state=TaskState.READY)).task_spec.name != task_id:
            task.run()

        codec = case.serializer
        frozen = Path(__file__).parent / 'data' / f'legacy_{dialect}_table.json'
        legacy_table = json.loads(frozen.read_text())
        for historical in (False, True):
            with self.subTest(historical=historical):
                wire = json.loads(codec.serialize_json(workflow))
                spec = wire['spec']
                binding = spec['task_specs'][task_id]
                if historical:
                    spec.pop('dmn_models')
                    for key in ('dmn_model_ref', 'dmn_namespace', 'dmn_decision_id', 'dmn_execution_profile', 'dmn_output_path'):
                        del binding[key]
                    binding['decision_table'] = legacy_table
                else:
                    source = spec['dmn_models'][binding['dmn_model_ref']]
                    self.assertIn('<', source['xml'])
                    self.assertEqual(binding['dmn_decision_id'], decision_id)
                    self.assertEqual(binding['dmn_execution_profile'], 'legacy')
                    self.assertIsNone(binding['dmn_output_path'])

                for _ in range(2):
                    restored = codec.from_dict(wire)
                    again = codec.to_dict(restored)['spec']
                    self.assertEqual(again['task_specs'][task_id], binding)
                    self.assertEqual(again.get('dmn_models'), spec.get('dmn_models'))
                restored.do_engine_steps()
                self.assertTrue(restored.completed)
                self.assertEqual(restored.data, expected)
