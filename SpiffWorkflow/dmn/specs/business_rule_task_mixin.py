# Copyright (C) 2023 Sartography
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

from SpiffWorkflow.exceptions import SpiffWorkflowException
from SpiffWorkflow.bpmn.exceptions import WorkflowTaskException
from SpiffWorkflow.specs.base import TaskSpec
from SpiffWorkflow.util.deep_merge import DeepMerge
from ..engine.standards import StandardsDecision


def _replace_output(data, path, value):
    """Copy the destination's ancestors so a failure cannot change the original."""
    if type(data) is not dict:
        raise ValueError("The decision output path crosses a non-context value")
    key, *rest = path
    result = data.copy()
    result[key] = _replace_output(data.get(key, {}), rest, value) if rest else value
    return result


class BusinessRuleTaskMixin(TaskSpec):
    """Task Spec for a bpmn:businessTask (DMB Decision Reference) node."""

    def __init__(self, wf_spec, name, dmnEngine, **kwargs):
        super().__init__(wf_spec, name, **kwargs)
        self.dmnEngine = dmnEngine
        self.resDict = None

    def _run_hook(self, my_task):
        try:
            if isinstance(self.dmnEngine, StandardsDecision):
                result = self.dmnEngine.evaluate(my_task.data)
                my_task.data = _replace_output(my_task.data, self.dmnEngine.output_path, result.value)
            else:
                my_task.data = DeepMerge.merge(my_task.data, self.dmnEngine.result(my_task))
            super()._run_hook(my_task)
        except SpiffWorkflowException as we:
            we.add_note(f"Business Rule Task '{my_task.task_spec.bpmn_name}'.")
            raise we
        except Exception as e:
            error = WorkflowTaskException(str(e), task=my_task)
            error.add_note(f"Business Rule Task '{my_task.task_spec.bpmn_name}'.")
            raise error
        return True
