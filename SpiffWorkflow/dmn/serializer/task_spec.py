# Copyright (C) 2023, 2026 Sartography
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

from copy import deepcopy

from ...bpmn.serializer.helpers.spec import TaskSpecConverter
from ..engine.DMNEngine import DMNEngine
from ..engine.feel_decisions import FeelDecision
from ..parser.catalog import ModelGraph
from ..specs.model import DecisionTable, HitPolicy, Input, InputEntry, Output, OutputEntry, Rule


_INPUT_FIELDS = ('id', 'label', 'name', 'expression', 'typeRef')
_OUTPUT_FIELDS = ('id', 'label', 'name', 'typeRef')


def _column_index(columns):
    return {column.id: column for column in columns}


def _column(columns, key, location):
    if not isinstance(columns, dict):  # Older callers can supply a column sequence.
        columns = _column_index(columns)
    try:
        return columns[key]
    except (KeyError, TypeError):
        raise ValueError(f"{location}: unknown column {key!r}") from None


class BaseBusinessRuleTaskConverter(TaskSpecConverter):
    """Save XML-backed decisions by reference. Keep historical tables in their original form."""

    def __init__(self, target_class, registry, typename=None, *, cancelled=None):
        super().__init__(target_class, registry, typename)
        self.cancelled = cancelled

    def to_dict(self, spec):
        attrs = self.get_default_attributes(spec)
        engine = spec.dmnEngine
        definition = engine.definition
        feel = isinstance(engine, FeelDecision)
        if definition.source is None:
            if feel:
                raise ValueError("A FEEL decision requires its source DMN")
            original = getattr(engine, 'saved_table', None)
            attrs['decision_table'] = deepcopy(original) if original is not None else self.decision_table_to_dict(definition)
        else:
            profile = getattr(engine, 'saved_profile', 'feel') if feel else 'legacy'
            attrs.update(dmn_model_ref=definition.source.ref, dmn_namespace=definition.model_namespace,
                         dmn_decision_id=definition.decision_id, dmn_execution_profile=profile,
                         dmn_output_path=list(engine.output_path) if feel else None)
            if feel and engine.model_graph:
                attrs['dmn_import_graph'] = engine.model_graph.saved()
            if feel and engine.result_format != 'json':
                attrs['dmn_result_format'] = engine.result_format
        return attrs

    def from_dict(self, dct, *, dmn_models=None):
        attrs = dct.copy()
        if ('dmn_model_ref' in attrs) == ('decision_table' in attrs):
            raise ValueError("A decision task requires exactly one model reference or unversioned table")
        if 'decision_table' in attrs:
            saved = attrs.pop('decision_table')
            table = self.decision_table_from_dict(saved)
            if attrs.pop('dmn_execution_profile', 'legacy') != 'legacy' or 'dmn_output_path' in attrs or 'dmn_result_format' in attrs or 'dmn_import_graph' in attrs:
                raise ValueError("An unversioned decision table requires the legacy profile")
            engine = DMNEngine(table)
            engine.saved_table = deepcopy(saved)
        else:
            ref = attrs.pop('dmn_model_ref')
            model = (dmn_models or {}).get(ref) if isinstance(ref, str) else None
            if model is None:
                raise ValueError(f"Missing saved DMN model {ref!r}")
            namespace, key = attrs.pop('dmn_namespace', None), attrs.pop('dmn_decision_id', None)
            if namespace != model.namespace or not isinstance(key, str) or (key not in model.decisions and key not in model.services):
                raise ValueError(f"Unknown saved decision {namespace!r}#{key!r}")
            profile = attrs.pop('dmn_execution_profile', None)
            if 'dmn_output_path' not in attrs:
                raise ValueError("Missing saved DMN output path")
            path = attrs.pop('dmn_output_path')
            if profile in ('feel', 'standards') and isinstance(path, list):
                graph = None
                if 'dmn_import_graph' in attrs:
                    graph = ModelGraph.restore(model, attrs.pop('dmn_import_graph'), dmn_models)
                elif key in model.services or model.node.find('dmn:import', model.nsmap) is not None:
                    raise ValueError(f'Missing saved DMN import graph for {key!r}')
                engine = model.bind(key, tuple(path), self.cancelled, result_format=attrs.pop('dmn_result_format', 'json'),
                                    graph=graph)
                # Keep the original spelling so a save does not break the previous reader.
                engine.saved_profile = profile
            elif profile == 'legacy' and path is None and 'dmn_result_format' not in attrs and 'dmn_import_graph' not in attrs and key in model.decisions:
                engine = model.legacy_engine()
            else:
                raise ValueError(f"Unsupported saved DMN execution profile or output path for {key!r}: {profile!r}")
        attrs['dmnEngine'] = engine
        return self.task_spec_from_dict(attrs)

    def decision_table_to_dict(self, table):
        """Write the historical record for a table with no XML source."""
        return {
            'id': table.id, 'name': table.name, 'hit_policy': table.hit_policy,
            'inputs': [{key: getattr(col, key) for key in _INPUT_FIELDS} for col in table.inputs],
            'outputs': [{key: getattr(col, key) for key in _OUTPUT_FIELDS} for col in table.outputs],
            'rules': [self.rule_to_dict(rule) for rule in table.rules],
        }

    def input_entry_to_dict(self, entry):
        return {'id': entry.id, 'input_id': entry.input.id, 'description': entry.description, 'lhs': list(entry.lhs)}

    def output_entry_to_dict(self, entry):
        return {'id': entry.id, 'output_id': entry.output.id, 'description': entry.description, 'text': entry.text}

    def rule_to_dict(self, rule):
        return {
            'id': rule.id, 'row_number': rule.row_number, 'description': rule.description,
            'input_entries': [self.input_entry_to_dict(entry) for entry in rule.inputEntries],
            'output_entries': [self.output_entry_to_dict(entry) for entry in rule.outputEntries],
        }

    def decision_table_from_dict(self, dct):
        if 'format_version' in dct:
            raise ValueError(f"Decision table {dct.get('id')!r}: unsupported format version {dct['format_version']!r}")
        inputs = tuple(Input(**col) for col in dct['inputs'])
        outputs = tuple(Output(**col) for col in dct['outputs'])
        by_input = _column_index(inputs)
        by_output = _column_index(outputs)
        rules = tuple(self.rule_from_dict(row, by_input, by_output, dct['id']) for row in dct['rules'])
        return DecisionTable(dct['id'], dct['name'], dct.get('hit_policy', HitPolicy.UNIQUE.value),
                             inputs, outputs, rules, legacy_snapshot=True)

    def input_entry_from_dict(self, dct, inputs, location='Input entry'):
        return InputEntry(dct['id'], _column(inputs, dct['input_id'], location), dct['description'], tuple(dct['lhs']))

    def output_entry_from_dict(self, dct, outputs, location='Output entry'):
        return OutputEntry(dct['id'], _column(outputs, dct['output_id'], location), dct['description'], dct['text'])

    def rule_from_dict(self, dct, inputs, outputs, decision_id=None):
        location = f"Decision {decision_id!r}, row {dct['id']!r}"
        return Rule(dct['id'], dct.get('row_number', 0), dct['description'],
                    tuple(self.input_entry_from_dict(entry, inputs, location) for entry in dct['input_entries']),
                    tuple(self.output_entry_from_dict(entry, outputs, location) for entry in dct['output_entries']))
