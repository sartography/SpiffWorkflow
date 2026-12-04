# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

import json
import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from lxml import etree

from SpiffWorkflow.bpmn.parser.ValidationException import ValidationException
from SpiffWorkflow.bpmn.serializer.helpers.dictionary import DictionaryConverter
from SpiffWorkflow.camunda.specs import BusinessRuleTask
from SpiffWorkflow.dmn.parser.BpmnDmnParser import BpmnDmnParser
from SpiffWorkflow.dmn.serializer import task_spec

DATA = Path(__file__).parent / 'data'


def _table(xml, *, trusted_tree=False):
    parser = BpmnDmnParser()
    if trusted_tree:
        # Some malformed tables fail schema validation before the table parser sees them.
        parser.add_dmn_xml(etree.fromstring(xml))
    else:
        parser.add_dmn_str(xml)
    return parser.get_engine('route', None).decision_table


class DecisionTableSnapshotTest(unittest.TestCase):
    CORRELATE = task_spec.BaseBusinessRuleTaskConverter

    def setUp(self):
        self.xml = (DATA / 'annotated_table.dmn').read_bytes()
        self.table = _table(self.xml)
        self.codec = self.CORRELATE(BusinessRuleTask, DictionaryConverter(),
                                    approved_model_digests={self.table.source_digest})
        self.snapshot = self.codec.decision_table_to_dict(self.table)

    def test_round_trip_keeps_order_source_and_metadata(self):
        wire = self.snapshot
        self.assertEqual(wire['format_version'], 1)
        self.assertEqual((wire['decision_id'], wire['decision_name'], wire['model_namespace']),
                         ('route', 'Route an order', 'urn:routing'))
        self.assertEqual((wire['hit_policy'], wire['expression_language'], wire['description']),
                         ('PRIORITY', 'python', 'Route selection'))
        col, out = wire['inputs'][0], wire['outputs'][0]
        self.assertEqual((col['expression'], col['typeRef'], col['input_values'], col['description']),
                         ('order.region', 'string', '"East", "West"', 'Delivery region'))
        self.assertEqual((out['output_values'], out['default_output_entry'], out['values_language']),
                         ('"High, urgent", "Normal"', '"Normal"', 'python'))
        self.assertEqual(wire['annotations'], ['Reason'])
        self.assertEqual([(r['id'], r['row_number']) for r in wire['rules']], [('r9', 1), ('r2', 2)])
        self.assertEqual(wire['rules'][0]['annotations'], ['Use the express route'])
        cell = wire['rules'][1]['input_entries'][0]
        self.assertEqual((cell['input_id'], cell['text'], cell['lhs']), ('region', '-', [None]))
        saved = deepcopy(wire)
        for _ in range(2):
            restored = self.codec.decision_table_from_dict(wire)
            self.assertEqual(restored, self.table)
            self.assertIs(restored.rules[0].inputEntries[0].input, restored.inputs[0])
            self.assertIs(restored.rules[1].outputEntries[0].output, restored.outputs[0])
            self.assertEqual(self.codec.decision_table_to_dict(restored), saved)
            self.assertEqual(wire, saved)
        wire['inputs'][0]['label'] = 'changed'
        wire['rules'][1]['input_entries'][0]['lhs'].clear()
        for table in (self.table, restored):
            self.assertEqual(self.codec.decision_table_to_dict(table), saved)

    def test_only_approved_xml_revision_opts_in(self):
        root = etree.fromstring(self.xml)
        element = root.find('.//{*}decisionTable')
        element.set('hitPolicy', 'COLLECT')
        element.set('aggregation', 'COUNT')
        updated = _table(etree.tostring(root))
        self.assertEqual(updated.aggregation, 'COUNT')
        self.assertNotEqual(self.table.source_digest, updated.source_digest)
        self.assertNotIn('format_version', self.codec.decision_table_to_dict(updated))
        self.assertEqual(self.table, _table(self.xml))
        self.assertNotEqual(self.table.rules[1].inputEntries[0].id, updated.rules[1].inputEntries[0].id)
        self.assertEqual(updated.rules[0].inputEntries[0].id, 'east')
        approved = self.CORRELATE(BusinessRuleTask, DictionaryConverter(), approved_model_digests={updated.source_digest})
        self.assertEqual(approved.decision_table_from_dict(approved.decision_table_to_dict(updated)).aggregation, 'COUNT')

    def test_digest_matches_the_xml_that_is_parsed(self):
        root = etree.fromstring(self.xml)
        parser = BpmnDmnParser()
        parser.add_dmn_xml(root)
        root.find('.//{*}decisionTable').set('name', 'Revised')
        revised = parser.get_engine('route', None).decision_table
        self.assertNotEqual(revised.source_digest, self.table.source_digest)
        self.assertNotIn('format_version', self.codec.decision_table_to_dict(revised))

    def test_historical_defaults_and_unrecorded_metadata(self):
        old = json.loads((DATA / 'legacy_camunda_table.json').read_text())
        del old['hit_policy'], old['rules'][0]['row_number']
        for _ in range(2):
            table = self.codec.decision_table_from_dict(old)
            self.assertEqual((table.hit_policy, table.rules[0].row_number), ('UNIQUE', 0))
            self.assertIsNone(table.outputs[0].output_values)
            self.assertIsNone(table.outputs[0].default_output_entry)
            self.assertIsNone(table.rules[0].inputEntries[0].text)
            self.assertIsNone(table.source_digest)
            self.assertNotIn('format_version', self.codec.decision_table_to_dict(table))

    def test_legacy_short_rows_preserve_the_recorded_predicates(self):
        old = json.loads((DATA / 'legacy_spiff_table.json').read_text())
        old['rules'][0]['input_entries'] = []
        table = self.codec.decision_table_from_dict(old)
        self.assertEqual(table.rules[0].inputEntries, ())
        self.assertEqual(self.codec.decision_table_to_dict(table), old)

    def test_xml_rule_cells_must_match_declared_columns(self):
        for kind, column in (('input', 'region'), ('output', 'service')):
            root = etree.fromstring(self.xml)
            row = root.find(".//{*}rule[@id='r9']")
            cell = row.find(f'{{*}}{kind}Entry')
            extra = deepcopy(cell)
            extra.set('id', 'extra')
            cell.addnext(extra)
            with self.subTest(kind=kind, width='long'), self.assertRaisesRegex(
                    ValidationException, f'route.*r9.*{kind} column.*extra'):
                _table(etree.tostring(root), trusted_tree=True)

            row.remove(extra)
            row.remove(cell)
            with self.subTest(kind=kind, width='short'), self.assertRaisesRegex(
                    ValidationException, f'route.*r9.*missing {kind} columns.*{column}'):
                _table(etree.tostring(root), trusted_tree=True)

    def test_cells_bind_by_id_even_if_column_order_changes(self):
        wire = self.snapshot
        wire['inputs'].insert(0, dict(wire['inputs'][0], id='extra'))
        for rule in wire['rules']:
            rule['input_entries'].append(dict(id=rule['id'] + '-extra', input_id='extra', description='', lhs=[None]))
        table = self.codec.decision_table_from_dict(wire)
        first, second = table.rules[0].inputEntries
        self.assertIs(first.input, table.inputs[1])
        self.assertIs(second.input, table.inputs[0])
        wire['rules'][0]['input_entries'][1]['input_id'] = 'region'
        with self.assertRaisesRegex(ValueError, 'r9.*repeated input column.*region'):
            self.codec.decision_table_from_dict(wire)
        wire['rules'][0]['input_entries'][1]['input_id'] = 'extra'
        wire['inputs'].append(dict(wire['inputs'][1]))
        with self.assertRaisesRegex(ValueError, 'duplicate ID.*region'):
            self.codec.decision_table_from_dict(wire)

    def test_invalid_version_and_references(self):
        for version in (2, True, None, '1'):
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, 'unsupported format version'):
                self.codec.decision_table_from_dict(dict(self.snapshot, format_version=version))
        for kind in ('input', 'output'):
            bad = deepcopy(self.snapshot)
            cells = bad['rules'][0][f'{kind}_entries']
            cells[0][f'{kind}_id'] = 'absent'
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "route.*r9.*absent"):
                self.codec.decision_table_from_dict(bad)
            cells.clear()
            with self.assertRaisesRegex(ValueError, f"route.*r9.*missing {kind} columns"):
                self.codec.decision_table_from_dict(bad)
        self.snapshot['rules'][1]['id'] = 'r9'
        with self.assertRaisesRegex(ValueError, 'duplicate ID.*r9'):
            self.codec.decision_table_from_dict(self.snapshot)
        with self.assertRaisesRegex(ValidationException, 'duplicate ID.*east'):
            _table(self.xml.replace(b'id="urgent"', b'id="east"'), trusted_tree=True)

    def test_programmatic_cell_must_match_the_declared_column(self):
        rule = self.table.rules[0]
        for column in (self.table.inputs[0]._replace(id='absent'), self.table.inputs[0]._replace(expression='other')):
            entry = rule.inputEntries[0]._replace(input=column)
            with self.subTest(column=column), self.assertRaisesRegex(ValueError, f"route.*r9.*{column.id}"):
                replace(self.table, rules=(rule._replace(inputEntries=(entry,)),))

    def test_one_indexed_lookup_per_cell(self):
        wire = self.snapshot
        row = wire['rules'][0]
        for kind, width in [('input', 12), ('output', 4)]:
            wire[kind + 's'] = [dict(wire[kind + 's'][0], id=f'{kind}{i}') for i in range(width)]
        wire['rules'] = []
        for n in range(100):
            rule = dict(row, id=f'r{n}', row_number=n + 1)
            for kind in ('input', 'output'):
                entries = kind + '_entries'
                rule[entries] = [dict(row[entries][0], id=f'r{n}-{col["id"]}', **{kind + '_id': col['id']})
                                 for col in wire[kind + 's']]
            wire['rules'].append(rule)

        lookups = []

        class Index(dict):
            def __getitem__(self, key):
                lookups.append(key)
                return super().__getitem__(key)

        with patch.object(task_spec, '_column_index', side_effect=lambda cols: Index((c.id, c) for c in cols)) as index:
            table = self.codec.decision_table_from_dict(wire)
        self.assertEqual(index.call_count, 2)
        self.assertEqual(lookups, [c.id for c in (*table.inputs, *table.outputs)] * 100)
