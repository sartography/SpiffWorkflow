import json

from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn import BpmnWorkflow

from .BpmnWorkflowTestCase import BpmnWorkflowTestCase

# Each pass adds four levels to the task tree, so 300 passes make it about 1200 levels deep.
PASSES = 300


class DeepLoopTest(BpmnWorkflowTestCase):
    """A loop must keep running after its task tree is more than 1000 levels deep."""

    def setUp(self):
        spec, subprocesses = self.load_workflow_spec('deep_loop.bpmn', 'deep_loop')
        self.workflow = BpmnWorkflow(spec, subprocesses)
        self.workflow.get_next_task(spec_name='StartEvent_1').data = {'passes': PASSES}
        self.workflow.do_engine_steps()

    def run_passes(self, passes):
        for _ in range(passes):
            self.workflow.refresh_timers()
            self.workflow.do_engine_steps()
            self.assertFalse(self.workflow.is_completed())
            ready = self.workflow.get_tasks(state=TaskState.READY, manual=True)
            self.assertEqual(len(ready), 1)
            ready[0].run()
            self.workflow.do_engine_steps()

    def serialize_and_restore(self):
        dct = json.loads(json.dumps(self.serializer.to_dict(self.workflow)))
        self.workflow = self.serializer.from_dict(dct)

    def assert_completed(self):
        self.assertTrue(self.workflow.is_completed())
        end = self.workflow.get_next_task(spec_name='EndEvent_1', state=TaskState.COMPLETED)
        self.assertIsNotNone(end)
        self.assertEqual(end.data['count'], PASSES)
        self.assertEqual(len(self.workflow.get_tasks()), len(self.workflow.tasks))

    def test_deep_loop(self):
        self.run_passes(PASSES)
        self.assert_completed()

    def test_deep_loop_after_serialization(self):
        self.run_passes(PASSES - 1)
        self.serialize_and_restore()
        self.assertFalse(self.workflow.is_completed())
        self.run_passes(1)
        self.assert_completed()
