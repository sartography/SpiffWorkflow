# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

import unittest
from unittest.mock import patch
from xml.sax.saxutils import escape

from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn import BpmnWorkflow
from SpiffWorkflow.bpmn.exceptions import WorkflowTaskException
from SpiffWorkflow.bpmn.serializer import BpmnWorkflowSerializer
from SpiffWorkflow.dmn.parser.BpmnDmnParser import BpmnDmnParser

from .StandardsDecisionTest import ADAPTERS, DATA
from .data.policy_pilots import policies
from .reference.pilot_cases import MATRIX, matrix, pilots
from .reference.policy_cases import same_value


def revisions(model):
    cell = f'id="{model["cell"]}"><text>'
    old = cell + escape(model['before']) + '</text>'
    if model['xml'].count(old) != 1:
        raise ValueError(f"Expected one cell {model['cell']} with the original value")
    yield 'before', model['xml'].encode()
    yield 'after', model['xml'].replace(old, cell + escape(model['after']) + '</text>').encode()


class PolicyPilotTest(unittest.TestCase):

    def test_python_policies(self):
        for model in pilots():
            evaluate, limit = {'queue': (policies.queue, 5000), 'invoice': (policies.invoice, 1000)}[model['decision']]
            for case in model['cases']:
                with self.subTest(decision=model['decision'], case=case['name']):
                    self.assertEqual(evaluate(**case['input']), case['before'])
                    self.assertEqual(evaluate(**case['input'], threshold=limit), case['after'])

    def test_fresh_and_restored_business_rule_tasks(self):
        for model in [*pilots(), *matrix(MATRIX)]:
            for revision, xml in revisions(model):
                for adapter in ADAPTERS:
                    with self.subTest(model=model.get('name', model['decision']), revision=revision, adapter=adapter[0].__name__):
                        self.check_adapter(adapter, model, revision, xml)

    def check_adapter(self, adapter, model, revision, xml):
        parser_cls, config, bpmn, process, task_id, old_id = adapter
        parser = parser_cls()
        source = (DATA.parent.parent / bpmn).read_bytes()
        parser.add_bpmn_str(source.replace(old_id.encode(), model['decision'].encode()))
        parser.add_dmn_str(xml)
        parser.bind_dmn(model['decision'], ('result',))
        spec = parser.get_spec(process)
        codec = BpmnWorkflowSerializer(BpmnWorkflowSerializer.configure(config))
        for case in model['cases']:
            with self.subTest(case=case['name']):
                workflow = BpmnWorkflow(spec)
                workflow.get_next_task(state=TaskState.READY).set_data(x=3, result='previous', **case['input'])
                while (task := workflow.get_next_task(state=TaskState.READY)).task_spec.name != task_id:
                    task.run()
                saved = codec.serialize_json(workflow)
                restored = BpmnWorkflowSerializer(BpmnWorkflowSerializer.configure(config)).deserialize_json(saved)
                for run in (workflow, restored):
                    task = run.get_next_task(state=TaskState.READY)
                    expected = case[revision]
                    with patch.object(run.script_engine, 'evaluate', side_effect=AssertionError('Python ran the decision')):
                        if isinstance(expected, dict) and 'error' in expected:
                            with self.assertRaisesRegex(WorkflowTaskException, expected['error']):
                                task.run()
                            self.assertEqual(task.data['result'], 'previous')
                        else:
                            task.run()
                            self.assertTrue(same_value(task.data['result'], expected, model.get('unordered')),
                                            (task.data['result'], expected))

    def test_invalid_policy_and_aggregate_fail_before_execution(self):
        source = next(matrix(['FIRST']))['xml']
        invalid = (
            (source.replace('hitPolicy="FIRST"', 'hitPolicy="FIRST" aggregation="SUM"'), 'unsupported standards hit policy'),
            (source.replace('FIRST', 'PRIORITY').replace('<outputValues id="ranks"><text>30, 20, 10</text></outputValues>', ''),
             'ranked output column'),
        )
        for xml, message in invalid:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                parser = BpmnDmnParser()
                parser.add_dmn_str(xml.encode())
                parser.bind_dmn('fees', ('result',))
