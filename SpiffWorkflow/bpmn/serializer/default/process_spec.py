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

from ....dmn.serializer.models import restore_models
from ..helpers.bpmn_converter import BpmnConverter
from SpiffWorkflow.bpmn.specs.mixins.multiinstance_task import LoopTask


class BpmnProcessSpecConverter(BpmnConverter):

    def restore_task_spec_extensions(self, dct, task_spec):
        if 'extensions' in dct:
            task_spec.extensions = dct.pop('extensions')

    def to_dict(self, spec):
        dct = {
            'name': spec.name,
            'description': spec.description,
            'file': spec.file,
            'task_specs': {},
            'io_specification': self.registry.convert(spec.io_specification),
            'data_objects': {name: self.registry.convert(obj) for name, obj in spec.data_objects.items()},
            'correlation_keys': spec.correlation_keys,
            'bpmn_start_events': [ts.name for ts in spec.bpmn_start_events],
        }
        for name, task_spec in spec.task_specs.items():
            task_dict = self.registry.convert(task_spec)
            dct['task_specs'][name] = task_dict
            if 'dmn_model_ref' in task_dict:
                engine = task_spec.dmnEngine
                records = dct.setdefault('dmn_models', {})
                graph = getattr(engine, 'model_graph', None)
                if graph:
                    for ns, model in graph.models.items():
                        source = model.source
                        record = {'xml': source.xml, 'filename': source.filename}
                        if graph.aliases[ns]:
                            record['imports'] = sorted(graph.aliases[ns])
                        records[source.ref] = record
                else:
                    source = engine.definition.source
                    records.setdefault(source.ref, {'xml': source.xml, 'filename': source.filename})

        return dct

    def from_dict(self, dct):

        spec = self.target_class(name=dct['name'], description=dct['description'], filename=dct['file'])
        # These are automatically created with a workflow and should be replaced
        del spec.task_specs['Start']
        spec.start = None
        del spec.task_specs['End']
        del spec.task_specs[f'{spec.name}.EndJoin']

        # Add the data specs
        spec.io_specification = self.registry.restore(dct.pop('io_specification', None))
        # fixme:  This conditional can be removed in the next release, just avoiding invalid a potential
        #  serialization issue for some users caught between official releases.
        if isinstance(dct.get('data_objects', {}), dict):
            spec.data_objects = {name: self.registry.restore(obj_dct) for name, obj_dct in dct.pop('data_objects', {}).items()}
        else:
            spec.data_objects = {}

        # Add messaging related stuff
        spec.correlation_keys = dct.pop('correlation_keys', {})

        loop_tasks = []
        models = restore_models(dct.get('dmn_models', {}))
        for name, task_dict in dct['task_specs'].items():
            if name == 'Root':
                continue
            task_dict = dict(task_dict, wf_spec=spec)
            kwargs = {'dmn_models': models} if 'dmn_model_ref' in task_dict else {}
            task_spec = self.registry.restore(task_dict, **kwargs)
            if name == 'Start':
                spec.start = task_spec
            if isinstance(task_spec, LoopTask):
                loop_tasks.append(task_spec)
            self.restore_task_spec_extensions(task_dict, task_spec)

        for task_spec in loop_tasks:
            child_spec = spec.task_specs.get(task_spec.task_spec)
            child_spec.completed_event.connect(task_spec.merge_child)

        spec.bpmn_start_events = [spec.task_specs.get(name) for name in dct.get('bpmn_start_events', [])]

        return spec

class AdHocSubprocessSpecConverter(BpmnProcessSpecConverter):

    def to_dict(self, spec):
        dct = super().to_dict(spec)
        dct['completion_condition'] = spec.completion_condition
        dct['parallel'] = True
        dct['cancel_remaining'] = True
        dct['conditional_paths'] = [sp.name for sp in spec.conditional_paths]
        return dct

    def from_dict(self, dct):

        completion_condition = dct.pop('completion_condition')
        parallel = dct.pop('parallel')
        cancel_remaining = dct.pop('cancel_remaining')
        conditional = dct.pop('conditional_paths')

        spec = super().from_dict(dct)
        spec.completion_condition = completion_condition
        spec.parallel = parallel
        spec.cancel_remaining = cancel_remaining

        for name in conditional:
            spec.conditional_paths.append(spec.task_specs.get(name))

        for task_spec in spec.task_specs.values():
            if spec.end.name in task_spec._outputs:
                task_spec.completed_event.connect(spec.path_complete)

        return spec
