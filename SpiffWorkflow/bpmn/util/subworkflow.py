# Copyright (C) 2012 Matthew Hampton, 2023 Sartography
#
# This file is part of SpiffWorkflow.
#
# SpiffWorkflow is free software; you can redistribute it and/or
# modify it under the terms of the GNU Lesser General Public
# License as published by the Free Software Foundation; either
# version 3.0 of the License, or (at your option) any later version.
#
# SpiffWorkflow is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
# Lesser General Public License for more details.
#
# You should have received a copy of the GNU Lesser General Public
# License along with this library; if not, write to the Free Software
# Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA
# 02110-1301  USA

from SpiffWorkflow import Workflow
from SpiffWorkflow.bpmn.specs.mixins.subworkflow_task import CallActivity
from .task import BpmnTaskIterator

class BpmnBaseWorkflow(Workflow):

    def __init__(self, spec, **kwargs):
        super().__init__(spec, **kwargs)
        if len(spec.data_objects) > 0:
            self.data['data_objects'] = {}
    
    @property
    def data_objects(self):
        return self.data.get('data_objects', {})

    def get_tasks_iterator(self, first_task=None, **kwargs):
        return BpmnTaskIterator(first_task or self.task_tree, **kwargs)

    def collect_task_log_extras(self):
        return {'call_path': self.call_path}


class BpmnSubWorkflow(BpmnBaseWorkflow):

    def __init__(self, spec, parent_task_id, top_workflow, **kwargs):
        self.parent_task_id = parent_task_id
        self.top_workflow = top_workflow
        self.correlations = {}
        self.depth = self._calculate_depth()
        self.call_path = self._calculate_call_path()
        super().__init__(spec, **kwargs)

    @property
    def script_engine(self):
        return self.top_workflow.script_engine

    @property
    def parent_workflow(self):
        task = self.top_workflow.get_task_from_id(self.parent_task_id)
        return task.workflow

    def _calculate_depth(self):
        current, depth = self, 0
        while current.parent_workflow is not None:
            depth += 1
            current = current.parent_workflow
        return depth

    def _calculate_call_path(self):
        # The ids of the call activities that led to this workflow, joined by '/'
        caller = self.top_workflow.get_task_from_id(self.parent_task_id)
        path = caller.workflow.call_path
        if isinstance(caller.task_spec, CallActivity):
            path = f'{path}/{caller.task_spec.name}' if path else caller.task_spec.name
        return path

    def get_task_from_id(self, task_id):
        return self.tasks.get(task_id)

    def _task_removed_notify(self, task):
        super()._task_removed_notify(task)
        self.top_workflow.task_removed_event(self, task)

    def collect_log_extras(self, dct=None):
        dct = super().collect_log_extras()
        dct.update({'parent_task_id': self.parent_task_id})
        return dct
