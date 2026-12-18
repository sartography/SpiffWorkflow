import json
from uuid import uuid4

from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn import BpmnWorkflow

from .BpmnWorkflowTestCase import BpmnWorkflowTestCase

# Each pass adds four levels to the task tree, so 300 passes make it about 1200 levels deep.
PASSES = 300


class DeepLoopTest(BpmnWorkflowTestCase):
    """A loop must keep running after its task tree is more than 1000 levels deep."""

    # The serialized workflow after PASSES - 1 passes, made once and shared by the tests
    deep_state = None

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

    def restore_deep_workflow(self):
        """Serialize and restore a workflow that has done PASSES - 1 passes."""
        if DeepLoopTest.deep_state is None:
            self.run_passes(PASSES - 1)
            DeepLoopTest.deep_state = json.dumps(self.serializer.to_dict(self.workflow))
        self.workflow = self.serializer.from_dict(json.loads(DeepLoopTest.deep_state))
        self.assertGreater(max(task.depth for task in self.workflow.tasks.values()), 1000)

    def assert_completed(self):
        self.assertTrue(self.workflow.is_completed())
        end = self.workflow.get_next_task(spec_name='EndEvent_1', state=TaskState.COMPLETED)
        self.assertIsNotNone(end)
        self.assertEqual(end.data['count'], PASSES)
        self.assertEqual(len(self.workflow.get_tasks()), len(self.workflow.tasks))

    def test_deep_loop(self):
        self.run_passes(PASSES)
        self.assertGreater(max(task.depth for task in self.workflow.tasks.values()), 1000)
        self.assert_completed()

    def test_deep_loop_after_serialization(self):
        self.restore_deep_workflow()
        self.assertFalse(self.workflow.is_completed())
        self.run_passes(1)
        self.assert_completed()

    def test_cancel_deep_loop_from_finished_root(self):
        self.restore_deep_workflow()
        self.workflow.task_tree.cancel()
        self.assertEqual(self.workflow.get_tasks(state=TaskState.NOT_FINISHED_MASK), [])

    def test_find_ancestor_in_deep_loop(self):
        self.restore_deep_workflow()
        poll = self.workflow.get_next_task(spec_name='Poll', state=TaskState.READY)
        self.assertTrue(poll.is_descendant_of(self.workflow.task_tree))
        self.assertIsNone(poll.find_ancestor('NoSuchSpec'))
        self.assertEqual(poll.find_ancestor('Init').task_spec.name, 'Init')

    def test_reset_deep_loop(self):
        self.restore_deep_workflow()
        children = dict((task.id, list(task._children)) for task in self.workflow.tasks.values())
        removed = []
        self.workflow.task_removed_event.connect(lambda workflow, task: removed.append(task.id))

        first_poll = self.workflow.get_next_task(spec_name='Poll', state=TaskState.COMPLETED)
        self.workflow.reset_from_task_id(first_poll.id)
        self.assertGreater(len(removed), 1000)
        # Each task is removed after its children
        position = dict((task_id, idx) for idx, task_id in enumerate(removed))
        for task_id in removed:
            for child_id in children[task_id]:
                self.assertLess(position[child_id], position[task_id])

        self.workflow.do_engine_steps()
        self.run_passes(1)
        self.assertFalse(self.workflow.is_completed())

    def test_drop_unfinished_children_in_deep_loop(self):
        self.restore_deep_workflow()
        finished = [task.id for task in self.workflow.get_tasks(state=TaskState.FINISHED_MASK)]
        self.workflow.task_tree._drop_children()
        self.assertEqual(self.workflow.get_tasks(state=TaskState.NOT_FINISHED_MASK), [])
        self.assertEqual([task.id for task in self.workflow.get_tasks()], finished)

    def test_drop_children_does_not_skip_a_missing_child(self):
        root = self.workflow.task_tree
        root._children.append(uuid4())
        self.assertRaises(AttributeError, root._drop_children, force=True)
