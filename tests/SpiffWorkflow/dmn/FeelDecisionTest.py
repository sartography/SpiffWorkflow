# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

import json
import unittest
from copy import deepcopy
from functools import partial
from pathlib import Path
from unittest.mock import Mock, patch

from lxml import etree

from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn import BpmnWorkflow
from SpiffWorkflow.bpmn.exceptions import WorkflowTaskException
from SpiffWorkflow.bpmn.parser.ValidationException import ValidationException
from SpiffWorkflow.bpmn.serializer import BpmnWorkflowSerializer
from SpiffWorkflow.camunda.parser.CamundaParser import CamundaParser
from SpiffWorkflow.camunda.serializer import DEFAULT_CONFIG as CAMUNDA_CONFIG
from SpiffWorkflow.dmn.parser.BpmnDmnParser import BpmnDmnParser
from SpiffWorkflow.spiff.parser import SpiffBpmnParser
from SpiffWorkflow.spiff.serializer import DEFAULT_CONFIG as SPIFF_CONFIG

DATA = Path(__file__).parent / 'data'
XML = (DATA / 'collect_scores.dmn').read_bytes()
PATH = ('decision', 'scores')
ADAPTERS = (
    (SpiffBpmnParser, SPIFF_CONFIG, 'spiff/data/business_rule_task.bpmn',
     'Process_bd2e724', 'Activity_0diq2z1', 'decision_1'),
    (CamundaParser, CAMUNDA_CONFIG, 'camunda/data/ExclusiveGatewayIfElseAndDecision.bpmn',
     'Process_1', 'TaskDecision', 'IntegerDecisionStringOutputTable'),
)


def bind(xml=XML, path=PATH, **kwargs):
    parser = BpmnDmnParser()
    parser.add_dmn_str(xml)
    return parser.bind_dmn('scores', path, **kwargs)


def compound_table():
    root = etree.fromstring(XML)
    col = root.find('.//{*}output')
    col.addnext(col.makeelement(col.tag, {'id': 'band', 'name': 'band', 'typeRef': 'string'}))
    for row, band in zip(root.findall('.//{*}rule'), ['"low"', '"high"']):
        entry = deepcopy(row.find('{*}outputEntry'))
        entry[0].text = band
        row.append(entry)
    duplicate = deepcopy(row)
    duplicate.set('id', 'anotherHigh')
    row.addnext(duplicate)
    return etree.tostring(root)


def ready(adapter, xml=XML, *, cancelled=None, feel=True, trusted_tree=False, decision_id='scores', result_format='json', path=PATH):
    parser_cls, config, bpmn, process, task_id, ref = adapter
    parser = parser_cls()
    parser.add_bpmn_file(str(DATA.parent.parent / bpmn))
    source = xml.replace(f'<decision id="{decision_id}"'.encode(), f'<decision id="{ref}"'.encode())
    if trusted_tree:
        parser.add_dmn_xml(etree.fromstring(source))
    else:
        parser.add_dmn_str(source)
    if feel:
        parser.bind_dmn(ref, path, cancelled=cancelled, result_format=result_format)
    wf = BpmnWorkflow(parser.get_spec(process))
    wf.get_next_task(state=TaskState.READY).set_data(x=3, rating=4, score=[6],
                                                     decision={'scores': [6], 'keep': 7}, unrelated='keep')
    while (task := wf.get_next_task(state=TaskState.READY)).task_spec.name != task_id:
        task.run()
    config = config.copy()
    if cancelled:
        cls = type(task.task_spec)
        config[cls] = partial(config[cls], cancelled=cancelled)
    return wf, BpmnWorkflowSerializer(BpmnWorkflowSerializer.configure(config)), task_id


class FeelDecisionTest(unittest.TestCase):

    def test_typed_atoms_and_matches(self):
        decision = bind()
        result = decision.evaluate({'rating': 4})
        self.assertCountEqual(result.value, [2, 9])
        self.assertEqual(result.rule_ids, ('low', 'high'))
        self.assertEqual(decision.evaluate({'rating': 2}), ([2], ('low',)))
        self.assertEqual(decision.evaluate({'rating': None}), (None, ()))
        for data in ({}, {'rating': True}, {'rating': 2**53}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                decision.evaluate(data)
        xml = XML.replace(b'typeRef="number"', b'').replace(b'&gt;= 2', b'false').replace(b'&gt; 3', b'-')
        xml = xml.replace(b'<text>2</text>', b'<text>true</text>').replace(b'<text>9</text>', b'<text>rating</text>')
        self.assertEqual(bind(xml).evaluate({'rating': False}).value, [True, False])
        self.assertEqual(bind(xml).evaluate({'rating': 0}).value, [0])
        self.assertEqual(bind(xml).evaluate({'rating': 'east'}).value, ['east'])

    def test_reject_unsupported_models_before_evaluation(self):
        for original, revised in ((b'hitPolicy="COLLECT"', b'hitPolicy="FIRST" aggregation="COUNT"'),
                                  (b'typeRef="number"', b'typeRef="unknown"'), (b'>9<', b'>undeclared<'),
                                  (b'>9<', b'>abs(rating)<'), (b'>9<', b'>' + b'7' * 257 + b'<'),
                                  (b'<inputExpression ', b'<inputExpression expressionLanguage="python" ')):
            with self.subTest(revised=revised), self.assertRaises(ValueError):
                bind(XML.replace(original, revised))
        for path in ('scores', (), ('decision.scores',), ('',)):
            with self.subTest(path=path), self.assertRaises(ValueError):
                bind(path=path)

    def test_limits_apply_to_tables_and_collected_values(self):
        root = etree.fromstring(XML)
        row = root.find('.//{*}rule')
        row.find('{*}outputEntry/{*}text').text = '"' + 'x' * 250 + '"'
        root.find('.//{*}output').set('typeRef', 'string')
        for n in range(1023):
            duplicate = deepcopy(row)
            duplicate.set('id', f'copy{n}')
            row.addnext(duplicate)
        with self.assertRaisesRegex(ValueError, 'dimensions'):
            bind(etree.tostring(root))
        row.getparent().remove(row.getnext())
        with self.assertRaisesRegex(ValueError, 'result exceeds'):
            bind(etree.tostring(root)).evaluate({'rating': 2})
        decision = bind()
        with patch('SpiffWorkflow.dmn.engine.feel_decisions.monotonic', side_effect=[0, 2]):
            with self.assertRaisesRegex(ValueError, 'time limit'):
                decision.evaluate({'rating': 4})

    def test_approval_is_for_one_source_revision(self):
        parser = BpmnDmnParser()
        parser.add_dmn_str(XML)
        first = parser.bind_dmn('scores', PATH)
        self.assertIs(parser.get_engine('scores', None), first)
        parser.add_dmn_str(XML.replace(b'>9<', b'>11<'))
        with self.assertRaisesRegex(ValueError, 'changed after host approval'):
            parser.get_engine('scores', None)
        self.assertEqual(parser.bind_dmn('scores', PATH).evaluate({'rating': 4}).value, [2, 11])
        self.assertEqual(first.evaluate({'rating': 4}).value, [2, 9])

    def test_workflow_writes_fresh_and_after_restore(self):
        pairs = [{'score': 2, 'band': 'low'}, {'score': 9, 'band': 'high'}, {'score': 9, 'band': 'high'}]
        for adapter in ADAPTERS:
            for xml, expected in ((XML, [2, 9]), (compound_table(), pairs)):
                with self.subTest(adapter=adapter[0].__name__, expected=expected):
                    wf, serializer, task_id = ready(adapter, xml)
                    for execution in (wf, serializer.deserialize_json(serializer.serialize_json(wf))):
                        decision = execution.spec.task_specs[task_id].dmnEngine
                        with patch.object(decision, 'evaluate', wraps=decision.evaluate) as feel, \
                             patch.object(execution.script_engine, 'evaluate', side_effect=AssertionError('Python called')) as python:
                            execution.do_engine_steps()
                        feel.assert_called_once()
                        python.assert_not_called()
                        self.assertTrue(execution.completed)
                        saved = serializer.deserialize_json(serializer.serialize_json(execution))
                        self.assertCountEqual(saved.data['decision']['scores'], expected)
                        self.assertEqual(saved.data['decision']['keep'], 7)
                        self.assertEqual((saved.data['unrelated'], saved.data['score']), ('keep', [6]))

    def test_saved_feel_profile_names_survive_restore_and_resave(self):
        for adapter in ADAPTERS:
            wf, codec, task_id = ready(adapter, path=('score',))
            saved = json.loads(codec.serialize_json(wf))
            binding = saved['spec']['task_specs'][task_id]
            self.assertEqual(binding['dmn_execution_profile'], 'feel')
            for profile in ('standards', 'feel'):
                with self.subTest(adapter=adapter[0].__name__, profile=profile):
                    # Before the rename, the same XML-backed decision used 'standards'.
                    binding['dmn_execution_profile'] = profile
                    resumed = codec.deserialize_json(json.dumps(saved))
                    again = json.loads(codec.serialize_json(resumed))
                    self.assertEqual(again['spec']['dmn_models'], saved['spec']['dmn_models'])
                    self.assertEqual(again['spec']['task_specs'][task_id], binding)
                    restored = codec.deserialize_json(json.dumps(again))
                    with patch.object(restored.script_engine, 'evaluate', side_effect=AssertionError('Python called')):
                        restored.do_engine_steps()
                    self.assertTrue(restored.completed)
                    self.assertEqual(restored.data['score'], [2, 9])
                    self.assertEqual(restored.data['decision'], {'scores': [6], 'keep': 7})

    def test_cancel_failure_and_invalid_path_leave_data_intact(self):
        for adapter in ADAPTERS:
            for failure in ('cancel', 'type', 'late output', 'path'):
                with self.subTest(adapter=adapter[0].__name__, failure=failure):
                    cancelled = Mock(side_effect=[False, False, True]) if failure == 'cancel' else None
                    xml = XML.replace(b'>9<', b'>"invalid"<') if failure == 'late output' else XML
                    wf, codec, _ = ready(adapter, xml, cancelled=cancelled)
                    wf = codec.deserialize_json(codec.serialize_json(wf))
                    task = wf.get_next_task(state=TaskState.READY)
                    if failure == 'type':
                        task.data['rating'] = 'wrong'
                    if failure == 'path':
                        task.data['decision'] = 'occupied'
                    before = deepcopy(task.data)
                    with self.assertRaises(WorkflowTaskException):
                        task.run()
                    self.assertEqual(task.data, before)

    def test_invalid_saved_decision_records_stop_restore(self):
        wf, codec, task_id = ready(ADAPTERS[0])
        wire = json.loads(codec.serialize_json(wf))
        writes = [
            ({'dmn_model_ref': 'missing'}, 'Missing saved DMN model'),
            ({'dmn_namespace': 'wrong'}, 'Unknown saved decision'),
            ({'dmn_decision_id': 'missing'}, 'Unknown saved decision'),
            ({'dmn_execution_profile': 'unknown'}, 'profile'),
            ({'dmn_execution_profile': 'standards', 'dmn_output_path': None}, 'output path'),
            ({'dmn_output_path': []}, 'workflow keys'),
            ({'dmn_output_path': None}, 'output path'),
            ({'decision_table': {}}, 'exactly one'),
        ]
        for changes, error in writes:
            payload = deepcopy(wire)
            payload['spec']['task_specs'][task_id].update(changes)
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, error):
                codec.from_dict(payload)
        for field, error in [('dmn_model_ref', 'exactly one'), ('dmn_execution_profile', 'profile'),
                             ('dmn_output_path', 'output path')]:
            payload = deepcopy(wire)
            del payload['spec']['task_specs'][task_id][field]
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, error):
                codec.from_dict(payload)

    def test_saved_model_resumes_when_a_new_import_would_fail_schema_validation(self):
        source = XML.replace(b'<definitions ', b'<definitions editorNote="Reviewed" ', 1)
        with self.assertRaisesRegex(ValidationException, 'declared schema'):
            BpmnDmnParser().add_dmn_str(source)
        for adapter in ADAPTERS:
            for feel, score, decision_scores in ((False, [6, 2], [6]), (True, [6], [2, 9])):
                with self.subTest(adapter=adapter[0].__name__, feel=feel):
                    wf, codec, _ = ready(adapter, source, feel=feel, trusted_tree=True)
                    saved = codec.serialize_json(wf)
                    original_models = json.loads(saved)['spec']['dmn_models']
                    self.assertIn('editorNote="Reviewed"', next(iter(original_models.values()))['xml'])
                    restored = codec.deserialize_json(saved)
                    self.assertEqual(codec.to_dict(restored)['spec']['dmn_models'], original_models)
                    restored.do_engine_steps()
                    self.assertTrue(restored.completed)
                    self.assertEqual(restored.data['decision']['scores'], decision_scores)
                    self.assertEqual(restored.data['score'], score)

    def test_restore_checks_saved_xml_before_reading_the_decision(self):
        wf, codec, _ = ready(ADAPTERS[0])
        wire = json.loads(codec.serialize_json(wf))
        record = next(iter(wire['spec']['dmn_models'].values()))
        source = record['xml'].split('?>')[-1]
        for xml, reason in (
            ('<definitions>', 'Invalid DMN XML'),
            ('<!DOCTYPE definitions>' + source, 'DTD'),
            (source.replace('href="#ratingInput"', 'href="other.dmn#ratingInput"'), 'external resource'),
            (source.replace('<definitions ', '<other ').replace('</definitions>', '</other>'), 'root element'),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValidationException, reason):
                record['xml'] = xml
                codec.from_dict(wire)
