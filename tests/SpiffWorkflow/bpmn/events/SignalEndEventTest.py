from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn import BpmnWorkflow

from ..BpmnWorkflowTestCase import BpmnWorkflowTestCase


class SignalEndEventTest(BpmnWorkflowTestCase):

    def setUp(self):
        spec, subprocesses = self.load_workflow_spec('signal-end-event.bpmn', 'signal_end_event')
        self.workflow = BpmnWorkflow(spec, subprocesses)

    def testSignalEndEventThrows(self):
        self.actual_test()

    def testSignalEndEventThrowsSaveRestore(self):
        self.actual_test(True)

    def actual_test(self, save_restore=False):
        self.workflow.do_engine_steps()
        catch = self.workflow.get_next_task(spec_name='catch')
        self.assertEqual(catch.state, TaskState.WAITING)
        if save_restore:
            self.save_restore()
        self.get_ready_user_tasks()[0].run()
        self.workflow.do_engine_steps()
        self.assertEqual(self.workflow.get_next_task(spec_name='catch').state, TaskState.COMPLETED)
        self.assertTrue(self.workflow.completed)
