from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn import BpmnEvent, BpmnWorkflow
from SpiffWorkflow.bpmn.specs.event_definitions import SignalEventDefinition

from .BpmnWorkflowTestCase import BpmnWorkflowTestCase


class LoopWithoutChoiceTest(BpmnWorkflowTestCase):
    """The request task has two inputs, and no gateway decides whether the loop that leads back to it is repeated."""

    def setUp(self):
        spec, subprocesses = self.load_workflow_spec('loop_without_choice.bpmn', 'loop_without_choice')
        self.workflow = BpmnWorkflow(spec, subprocesses)
        self.workflow.do_engine_steps()

    def run_task(self, name, save_restore, **data):
        if save_restore:
            self.save_restore()
        tasks = [t for t in self.get_ready_user_tasks() if t.task_spec.name == name]
        self.assertEqual(len(tasks), 1)
        tasks[0].set_data(**data)
        tasks[0].run()
        self.workflow.do_engine_steps()

    def assert_ready(self, *names):
        self.assertCountEqual([t.task_spec.name for t in self.get_ready_user_tasks()], names)

    def test_only_first_iteration_is_definite(self):

        tasks = self.workflow.get_tasks(spec_name='request')
        self.assertEqual([t.state for t in tasks], [TaskState.READY, TaskState.LIKELY])
        self.assertTrue(tasks[1].is_descendant_of(tasks[0]))

    def test_repeat_loop(self):
        self.repeat_loop(False)

    def test_repeat_loop_save_restore(self):
        self.repeat_loop(True)

    def repeat_loop(self, save_restore):

        self.assert_ready('request')
        for iteration in range(5):
            self.run_task('request', save_restore, iteration=iteration)
            self.assert_ready('confirm', 'extra_info')
            # This throws the event that cancels the other branch and returns to the request
            self.run_task('confirm', save_restore)
            self.assert_ready('request')

        self.run_task('request', save_restore, iteration='last')
        # This throws the event that cancels the loop
        self.run_task('extra_info', save_restore)
        self.assert_ready('show_message')
        self.run_task('show_message', save_restore)
        self.assertTrue(self.workflow.completed)
        self.assertEqual(self.workflow.data['iteration'], 'last')


class BoundaryEventToSameTaskTest(BpmnWorkflowTestCase):
    """The first task has two inputs, one of them from its own boundary event."""

    def setUp(self):
        spec, subprocesses = self.load_workflow_spec('boundary_event_to_same_task.bpmn', 'boundary_event_to_same_task')
        self.workflow = BpmnWorkflow(spec, subprocesses)
        self.workflow.do_engine_steps()

    def restart(self):
        self.workflow.catch(BpmnEvent(SignalEventDefinition('restart'), {}))
        self.workflow.do_engine_steps()

    def assert_active(self, *names):
        tasks = self.workflow.get_tasks(state=TaskState.READY|TaskState.WAITING)
        self.assertCountEqual([t.task_spec.name for t in tasks], names)

    def test_restart(self):
        self.run_restarted(False)

    def test_restart_save_restore(self):
        self.run_restarted(True)

    def run_restarted(self, save_restore):

        for _ in range(3):
            self.restart()
            if save_restore:
                self.save_restore()
            self.assert_active('first', 'first_restart')

        self.get_ready_user_tasks()[0].run()
        self.workflow.do_engine_steps()
        # The boundary event has to be cancelled, so it can't start the first task again
        self.assert_active('second')
        self.restart()
        self.assert_active('second')

        self.get_ready_user_tasks()[0].run()
        self.workflow.do_engine_steps()
        self.assertTrue(self.workflow.completed)
