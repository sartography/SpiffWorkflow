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

from ...bpmn.serializer.helpers.spec import TaskSpecConverter
from ..engine.DMNEngine import DMNEngine
from ..engine.standards import StandardsDecision
from ..specs.model import DecisionTable, HitPolicy, Input, InputEntry, Output, OutputEntry, Rule


_VERSION = 1
_TABLE_FIELDS = ('decision_id', 'decision_name', 'model_namespace', 'source_digest',
                 'expression_language', 'aggregation', 'description')
_INPUT_FIELDS = ('id', 'label', 'name', 'expression', 'typeRef')
_INPUT_METADATA = ('input_values', 'expression_language', 'values_language', 'description')
_OUTPUT_FIELDS = ('id', 'label', 'name', 'typeRef')
_OUTPUT_METADATA = ('output_values', 'default_output_entry', 'values_language', 'default_language', 'description')


def _fields(obj, names):
    return {name: getattr(obj, name) for name in names}


def _column_index(columns):
    return {column.id: column for column in columns}


def _column(columns, key, location):
    if not isinstance(columns, dict):  # Older callers pass a column sequence directly.
        columns = _column_index(columns)
    try:
        return columns[key]
    except (KeyError, TypeError):
        raise ValueError(f"{location}: unknown column {key!r}") from None


class BaseBusinessRuleTaskConverter(TaskSpecConverter):
    """Read unversioned snapshots and SpiffWorkflow decision-table snapshot v1.

    New imports use the unversioned writer by default. Once all readers support
    snapshot v1, pass the approved XML model digests in approved_model_digests.
    A restored task keeps its recorded snapshot format.

    For standards execution, map (process name, task name) to the decision
    returned by bind_dmn() for the trusted BPMN revision. Use the same mapping
    when restoring that workflow. Other tasks keep their legacy bindings.
    """

    def __init__(self, target_class, registry, typename=None, *, approved_model_digests=(), standards_decisions=()):
        super().__init__(target_class, registry, typename)
        self.approved_model_digests = frozenset(approved_model_digests)
        # A host supplies bindings from authoritative XML, never from the snapshot it is reading.
        self.standards_decisions = dict(standards_decisions)

    def to_dict(self, spec):
        dct = self.get_default_attributes(spec)
        engine = spec.dmnEngine
        standards = isinstance(engine, StandardsDecision)
        approved = self.standards_decisions.get((spec._wf_spec.name, spec.name)) if self.standards_decisions else None
        if standards != (approved is not None):
            raise ValueError("Decision binding has no host approval")
        if standards:
            if engine.output_path != approved.output_path or engine.decision_table != approved.decision_table:
                raise ValueError("Decision does not match its approved XML and output binding")
            dct['dmn_output_path'] = list(engine.output_path)
        table = self.decision_table_to_dict(engine.decision_table, standards=standards)
        dct['decision_table'] = table
        if 'format_version' in table:
            dct['dmn_execution_profile'] = 'standards' if standards else 'legacy'
        return dct

    def from_dict(self, dct):
        attrs = dct.copy()
        table = self.decision_table_from_dict(attrs.pop('decision_table'))
        profile = attrs.pop('dmn_execution_profile', 'legacy' if table.snapshot_version is None else None)
        approved = self.standards_decisions.get((attrs['wf_spec'].name, attrs['name'])) if self.standards_decisions else None
        if approved is not None or profile == 'standards':
            path = attrs.pop('dmn_output_path', None)
            if profile != 'standards' or table.snapshot_version != _VERSION:
                raise ValueError("Decision snapshot does not match the approved standards profile")
            if approved is None or path != list(approved.output_path) or table != approved.decision_table:
                raise ValueError("Decision snapshot does not match its approved XML and output binding")
            attrs['dmnEngine'] = approved
        elif profile != 'legacy' or 'dmn_output_path' in attrs:
            raise ValueError(f"Decision {table.decision_id or table.id!r}: unsupported execution profile {profile!r}")
        else:
            attrs['dmnEngine'] = DMNEngine(table)
        return self.task_spec_from_dict(attrs)

    def decision_table_to_dict(self, table, *, standards=False):
        """Return independent JSON values for the table and its ordered rules."""
        versioned = standards or table.snapshot_version == _VERSION or (
            table.source_digest is not None and table.source_digest in self.approved_model_digests)
        input_fields = _INPUT_FIELDS + _INPUT_METADATA if versioned else _INPUT_FIELDS
        output_fields = _OUTPUT_FIELDS + _OUTPUT_METADATA if versioned else _OUTPUT_FIELDS
        result = {
            'id': table.id, 'name': table.name, 'hit_policy': table.hit_policy,
            'inputs': [_fields(col, input_fields) for col in table.inputs],
            'outputs': [_fields(col, output_fields) for col in table.outputs],
            'rules': [self.rule_to_dict(rule, versioned) for rule in table.rules],
        }
        if versioned:
            result.update(format_version=_VERSION, annotations=list(table.annotations), **_fields(table, _TABLE_FIELDS))
        return result

    def input_entry_to_dict(self, entry, versioned=False):
        result = {'id': entry.id, 'input_id': entry.input.id, 'description': entry.description, 'lhs': list(entry.lhs)}
        if versioned:
            result['text'] = entry.text
            if entry.expression_language is not None:
                result['expression_language'] = entry.expression_language
        return result

    def output_entry_to_dict(self, entry, versioned=False):
        result = {'id': entry.id, 'output_id': entry.output.id, 'description': entry.description, 'text': entry.text}
        if versioned and entry.expression_language is not None:
            result['expression_language'] = entry.expression_language
        return result

    def rule_to_dict(self, rule, versioned=False):
        result = {
            'id': rule.id, 'row_number': rule.row_number, 'description': rule.description,
            'input_entries': [self.input_entry_to_dict(entry, versioned) for entry in rule.inputEntries],
            'output_entries': [self.output_entry_to_dict(entry, versioned) for entry in rule.outputEntries],
        }
        if versioned and rule.annotations:
            result['annotations'] = list(rule.annotations)
        return result

    def decision_table_from_dict(self, dct):
        """Restore an embedded table using one column lookup per cell, without consuming dct."""
        version = dct.get('format_version')
        if 'format_version' in dct and (type(version) is not int or version != _VERSION):
            raise ValueError(f"Decision table {dct['id']!r}: unsupported format version {version!r}")
        inputs = tuple(Input(**col) for col in dct['inputs'])
        outputs = tuple(Output(**col) for col in dct['outputs'])
        input_index, output_index = _column_index(inputs), _column_index(outputs)
        decision_id = dct.get('decision_id') or dct['id']
        rules = tuple(self.rule_from_dict(row, input_index, output_index, decision_id, version) for row in dct['rules'])
        metadata = {key: dct[key] for key in _TABLE_FIELDS if key in dct} if version else {}
        return DecisionTable(
            dct['id'], dct['name'], dct['hit_policy'] if version else dct.get('hit_policy', HitPolicy.UNIQUE.value),
            inputs, outputs, rules, snapshot_version=version, legacy_snapshot=version is None,
            annotations=tuple(dct.get('annotations', ())), **metadata)

    def input_entry_from_dict(self, dct, inputs, location='Input entry'):
        column = _column(inputs, dct['input_id'], location)
        return InputEntry(dct['id'], column, dct['description'], tuple(dct['lhs']),
                          dct.get('text'), dct.get('expression_language'))

    def output_entry_from_dict(self, dct, outputs, location='Output entry'):
        column = _column(outputs, dct['output_id'], location)
        return OutputEntry(dct['id'], column, dct['description'], dct['text'], dct.get('expression_language'))

    def rule_from_dict(self, dct, inputs, outputs, decision_id=None, version=None):
        location = f"Decision {decision_id!r}, row {dct['id']!r}"
        return Rule(
            dct['id'], dct['row_number'] if version else dct.get('row_number', 0), dct['description'],
            tuple(self.input_entry_from_dict(entry, inputs, location) for entry in dct['input_entries']),
            tuple(self.output_entry_from_dict(entry, outputs, location) for entry in dct['output_entries']),
            tuple(dct.get('annotations', ())))
