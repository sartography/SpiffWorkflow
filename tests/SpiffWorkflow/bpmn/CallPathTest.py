from SpiffWorkflow.bpmn import BpmnWorkflow

from .BpmnWorkflowTestCase import BpmnWorkflowTestCase


class CallPathTest(BpmnWorkflowTestCase):

    def setUp(self):
        spec, subprocesses = self.load_workflow_spec('call_path/*.bpmn', 'Top')
        self.workflow = BpmnWorkflow(spec, subprocesses)

    def test_task_logs_include_call_path(self):
        with self.assertLogs('spiff.task', level='INFO') as logs:
            self.workflow.do_engine_steps()
        self.assertTrue(self.workflow.completed)
        paths = {(record.workflow_spec, record.call_path) for record in logs.records}
        self.assertEqual(paths, {
            ('Top', ''),
            ('Embedded', ''),
            ('Middle', 'FirstCall'),
            ('Leaf', 'FirstCall/InnerCall'),
            ('Middle', 'SecondCall'),
            ('Leaf', 'SecondCall/InnerCall'),
        })

    def test_call_path_survives_serialization(self):
        self.workflow.do_engine_steps()
        self.save_restore()
        paths = {(task.workflow.spec.name, task.workflow.call_path) for task in self.workflow.get_tasks()}
        self.assertIn(('Leaf', 'SecondCall/InnerCall'), paths)
        self.assertIn(('Embedded', ''), paths)
