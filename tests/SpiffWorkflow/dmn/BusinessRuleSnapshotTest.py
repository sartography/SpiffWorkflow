# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

import json
import unittest
from functools import partial
from pathlib import Path

from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn import BpmnWorkflow
from SpiffWorkflow.bpmn.serializer import BpmnWorkflowSerializer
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

        config = adapter.DEFAULT_CONFIG.copy()
        cls = type(decision)
        digest = decision.dmnEngine.decision_table.source_digest
        config[cls] = partial(config[cls], approved_model_digests={digest})
        enabled = BpmnWorkflowSerializer(BpmnWorkflowSerializer.configure(config))
        frozen = Path(__file__).parent / 'data' / f'legacy_{dialect}_table.json'
        legacy_table = json.loads(frozen.read_text())

        for writer in (case.serializer, enabled):
            with self.subTest(versioned=writer is enabled):
                wire = json.loads(writer.serialize_json(workflow))
                binding = wire['spec']['task_specs'][task_id]
                if writer is enabled:
                    self.assertEqual(binding['decision_table']['decision_id'], decision_id)
                    self.assertEqual(binding['decision_table']['source_digest'], digest)
                    self.assertEqual(binding.pop('dmn_execution_profile'), 'legacy')
                    with self.assertRaisesRegex(ValueError, f'{decision_id}.*profile'):
                        case.serializer.deserialize_json(json.dumps(wire))
                    binding['dmn_execution_profile'] = 'other'
                    with self.assertRaisesRegex(ValueError, 'unsupported execution profile'):
                        case.serializer.deserialize_json(json.dumps(wire))
                    binding['dmn_execution_profile'] = 'legacy'
                else:
                    # Recorded on 8d1dd998, alongside the original adapter BPMN and DMN fixtures.
                    self.assertEqual(binding['decision_table'], legacy_table)
                    self.assertNotIn('dmn_execution_profile', binding)
                    binding['decision_table'] = legacy_table

                # Resume on the other writer configuration, without a model repository.
                reader = case.serializer if writer is enabled else enabled
                restored = reader.deserialize_json(json.dumps(wire))
                again = json.loads(reader.serialize_json(restored))
                self.assertEqual(again['spec']['task_specs'][task_id], binding)
                restored = reader.deserialize_json(json.dumps(again))
                restored.do_engine_steps()
                self.assertTrue(restored.completed)
                self.assertEqual(restored.data, expected)
