# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

import unittest
from copy import deepcopy
from unittest.mock import patch

from lxml import etree

from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn import BpmnWorkflow
from SpiffWorkflow.bpmn.exceptions import WorkflowTaskException
from SpiffWorkflow.bpmn.parser.ValidationException import ValidationException
from SpiffWorkflow.dmn.engine.standards import StandardsDecision
from SpiffWorkflow.dmn.parser.BpmnDmnParser import BpmnDmnParser, SCHEMAS

from .StandardsDecisionTest import ADAPTERS, DATA, PATH, XML, ready

GRAPH = (DATA / 'decision_graph.dmn').read_bytes()
EDIT = GRAPH.replace(b'<outputEntry><text>rating', b'<outputEntry><text>9')


def load(xml=GRAPH):
    parser = BpmnDmnParser()
    parser.add_dmn_str(xml, 'review.dmn')
    return parser


def report(rating):
    return [{'left': [[rating]], 'right': [[rating]]}]


class DecisionGraphTest(unittest.TestCase):

    CORRELATE = BpmnDmnParser

    def test_shared_decision_runs_once_per_call(self):
        model = load()
        root = model.bind_dmn('urn:review#scores', PATH)
        run = StandardsDecision._evaluate
        with patch.object(StandardsDecision, '_evaluate', autospec=True, side_effect=run) as calls:
            for rating in (4, 7):
                data = {'rating': rating, 'Base': 'ignore', 'Left': False}
                self.assertEqual(root.evaluate(data), (report(rating), ('report',)))
                self.assertEqual(data, {'rating': rating, 'Base': 'ignore', 'Left': False})
                self.assertCountEqual([call.args[0].decision_table.decision_id for call in calls.call_args_list],
                                      ['base', 'left', 'right', 'scores'])
                calls.reset_mock()
        self.assertEqual(model.bind_dmn('base', PATH).evaluate({'rating': 5}).value, [5])
        qualified = load(GRAPH.replace(b'#ratingInput', b'urn:review#ratingInput'))
        self.assertEqual(qualified.bind_dmn('scores', PATH).evaluate({'rating': 5}).value, report(5))
        with self.assertRaisesRegex(ValueError, "base.*missing required input 'rating'"):
            root.evaluate({'Base': [5]})

    def test_model_identity_and_knowledge_source_metadata(self):
        schema = etree.XMLSchema(file=SCHEMAS['https://www.omg.org/spec/DMN/20191111/MODEL/'])
        schema.assertValid(etree.fromstring(GRAPH))
        parser = load()
        model = parser.get_dmn_model('urn:review#right')
        self.assertEqual(set(model.decisions), {'scores', 'left', 'right', 'base'})
        self.assertEqual(set(model.input_data), {'ratingInput'})
        policy = model.knowledge_sources['policy']
        self.assertEqual((policy.get('name'), policy.get('locationURI')), ('Review policy', 'urn:policy'))
        self.assertEqual((policy.findtext('{*}description'), policy.findtext('{*}type')), ('Rules for the review.', 'policy'))
        self.assertEqual(model.decisions['base'].find('.//{*}requiredAuthority').get('href'), '#policy')
        parser.add_dmn_str(EDIT.replace(b'urn:review', b'urn:other'), 'other.dmn')
        with self.assertRaisesRegex(ValidationException, 'Ambiguous.*scores.*review.dmn.*other.dmn'):
            parser.bind_dmn('scores', PATH)
        self.assertEqual(parser.bind_dmn('urn:other#scores', PATH).evaluate({'rating': 4}).value, report(9))
        self.assertEqual(parser.bind_dmn('review.dmn#scores', PATH).evaluate({'rating': 4}).value, report(4))
        parser.add_dmn_str(EDIT, 'copy.dmn')
        with self.assertRaisesRegex(ValidationException, 'Ambiguous.*urn:review#base'):
            parser.get_dmn_model('urn:review#base')
        self.assertIs(parser.get_dmn_model('review.dmn#base'), model)

    def test_rejects_invalid_dependencies_before_execution(self):
        for old, new, error in (
                (b'urn:review#base', b'#absent', 'left.*requiredDecision.*absent'),
                (b'#ratingInput', b'#left', 'base.*requiredInput.*left'),
                (b'urn:review#base', b'other.dmn#base', 'left.*other.dmn#base'),
                (b'href="urn:review#base"', b'xml:base="other.dmn" href="#base"', 'left.*requiredDecision'),
                (b'urn:review#base', b'#scores', 'cycle.*scores -> left -> scores'),
                (b'name="Right"', b'name="Left"', 'scores.*ambiguous input name.*Left'),
                (b'href="#left"/>', b'href="#left"/><requiredInput href="#ratingInput"/>', 'scores.*one.*target'),
                (b'id="policy"', b'id="left"', 'Ambiguous DMN element ID.*left'),
                (b'<informationRequirement><requiredInput href="#ratingInput"/></informationRequirement>',
                 b'', 'base.*missing information requirement.*rating'),
                (b'>Left</text></inputExpression>', b'>Base</text></inputExpression>', 'scores.*requirement.*Base')):
            with self.subTest(change=new), self.assertRaisesRegex((ValueError, ValidationException), error):
                # Exercise graph binding itself, including trees rejected earlier by source admission.
                parser = BpmnDmnParser()
                parser.add_dmn_xml(etree.fromstring(GRAPH.replace(old, new)), 'review.dmn')
                parser.add_dmn_str(GRAPH, 'other.dmn')
                parser.bind_dmn('review.dmn#scores', PATH)

    def test_binding_uses_the_registered_xml_revision(self):
        parser = BpmnDmnParser()
        xml = etree.fromstring(GRAPH)
        parser.add_dmn_xml(xml, 'review.dmn')
        first = parser.bind_dmn('scores', PATH)
        base = xml.find("./{*}decision[@id='base']")
        base.find('.//{*}outputEntry/{*}text').text = '9'
        with self.assertRaisesRegex(ValueError, 'changed after host approval'):
            parser.get_engine('scores', None)
        with self.assertRaisesRegex(ValueError, 'Add the revised document'):
            parser.bind_dmn('scores', PATH)
        parser.add_dmn_xml(xml, 'review.dmn')
        self.assertEqual(parser.bind_dmn('scores', PATH).evaluate({'rating': 4}).value, report(9))
        self.assertEqual(first.evaluate({'rating': 4}).value, report(4))

    def test_legacy_tasks_keep_their_table_lookup_and_reject_graphs(self):
        parser = load(XML)
        parser.add_dmn_str(XML.replace(b'>9<', b'>12<'), 'second.dmn')
        self.assertEqual(parser.get_engine('scores', None).decision_table.rules[1].outputEntries[0].text, '12')
        with self.assertRaisesRegex(ValidationException, 'Ambiguous.*scores'):
            parser.bind_dmn('scores', PATH)
        parser.bind_dmn('review.dmn#scores', PATH)
        with self.assertRaisesRegex(ValidationException, 'Ambiguous.*scores'):
            parser.get_engine('scores', None)
        parser.add_dmn_str(XML.replace(b'id="scores"', b'id="renamed"'), 'review.dmn')
        for ref in ('scores', '#scores', 'urn:spiff:test:scores#scores'):
            with self.subTest(ref=ref), self.assertRaisesRegex(ValueError, 'changed after host approval'):
                parser.get_engine(ref, None)
        with self.assertRaisesRegex(ValidationException, 'approved standards binding'):
            load().get_engine('scores', None)
        single = XML.replace(b'requiredInput href="#ratingInput"', b'requiredDecision href="#elsewhere"')
        self.assertEqual(load(single).get_engine('scores', None).decision_table.decision_id, 'scores')

    def test_graph_limits_and_cancellation_precede_the_workflow_write(self):
        # The same result can feed several columns. Charge its full size each time.
        graph = etree.fromstring(GRAPH)
        table = graph.find("./{*}decision[@id='base']/{*}decisionTable")
        table.find('{*}output').set('typeRef', 'string')
        row = table.find('{*}rule')
        row.find('{*}outputEntry/{*}text').text = '"' + 'x' * 250 + '"'
        for _ in range(79):
            table.append(deepcopy(row))
        for xml, cancelled, error in ((etree.tostring(graph), None, 'size limit'), (GRAPH, lambda: True, 'cancelled')):
            wf, _, _ = ready(ADAPTERS[0], xml, cancelled=cancelled)
            task = wf.get_next_task(state=TaskState.READY)
            before = deepcopy(task.data)
            with self.assertRaisesRegex(WorkflowTaskException, error):
                task.run()
            self.assertEqual(task.data, before)
        with self.assertRaisesRegex(ValueError, 'Unsupported FEEL value'):
            load(GRAPH.replace(b'typeRef="number"', b'')).bind_dmn('scores', PATH).evaluate({'rating': [1]})

    def test_graph_limit_applies_only_to_reachable_decisions(self):
        model = etree.fromstring(GRAPH)
        branch = model.find("./{*}decision[@id='right']")
        parent = 'base'
        for i in range(128):
            child = deepcopy(branch)
            key = f'child{i}'
            child.set('id', key)
            child.find('{*}variable').set('name', 'Base')
            child.find('.//{*}requiredDecision').set('href', '#' + parent)
            model.append(child)
            parent = key
        parser = load(etree.tostring(model))
        self.assertEqual(parser.bind_dmn('base', PATH).evaluate({'rating': 3}).value, [3])
        parser.bind_dmn('child126', PATH)
        with self.assertRaisesRegex(ValueError, "child127.*128 decisions"):
            parser.bind_dmn('child127', PATH)

    def test_edited_dependency_invalidates_cached_callers_and_preserves_saved_work(self):
        for adapter in ADAPTERS:
            parser_cls, _, bpmn, process, task_id, ref = adapter
            with self.subTest(adapter=parser_cls.__name__):
                parser = parser_cls()
                parser.add_bpmn_file(str(DATA.parent.parent / bpmn))
                old = GRAPH.replace(b'id="scores"', f'id="{ref}"'.encode())
                parser.add_dmn_str(old, 'review.dmn')
                parser.bind_dmn(ref, PATH)
                first = parser.get_spec(process)
                self.assertIs(first, parser.get_spec(process))
                pending = BpmnWorkflow(first)
                pending.get_next_task(state=TaskState.READY).set_data(rating=4, x=3)
                wf, codec, _ = ready(adapter, GRAPH)
                saved = codec.serialize_json(wf)

                parser.add_dmn_str(old.replace(b'<outputEntry><text>rating', b'<outputEntry><text>9'), 'review.dmn')
                for _ in range(2):
                    with self.assertRaisesRegex((ValueError, ValidationException), 'changed after host approval'):
                        parser.get_spec(process)
                parser.bind_dmn(ref, PATH)
                current = BpmnWorkflow(parser.get_spec(process))
                current.get_next_task(state=TaskState.READY).set_data(rating=4, x=3)
                _, new_codec, _ = ready(adapter, EDIT)
                for execution, expected in ((pending, 4), (new_codec.deserialize_json(saved), 4), (current, 9)):
                    task = execution.get_next_task(state=TaskState.READY)
                    while task.task_spec.name != task_id:
                        task.run()
                        task = execution.get_next_task(state=TaskState.READY)
                    with patch.object(execution.script_engine, 'evaluate', side_effect=AssertionError('Python called')):
                        task.run()
                    execution.do_engine_steps()
                    self.assertTrue(execution.completed)
                    self.assertEqual(execution.data['decision']['scores'], report(expected))
                    self.assertTrue({'Base', 'Left', 'Right'}.isdisjoint(execution.data))

    def test_two_tasks_and_a_subprocess_share_the_archived_model(self):
        from SpiffWorkflow.dmn.serializer import models
        wf, codec, task_id = ready(ADAPTERS[0], GRAPH)
        first = wf.spec.task_specs[task_id]
        model_xml = first.dmnEngine.decision_table.source.xml
        parser = BpmnDmnParser()
        parser.add_dmn_str(model_xml)
        type(first)(wf.spec, 'AlsoBase', dmnEngine=parser.bind_dmn('base', ('base',)))
        child, _, _ = ready(ADAPTERS[0], GRAPH)
        wf.subprocess_specs['child'] = child.spec
        wire = codec.to_dict(wf)
        self.assertEqual(len(wire['spec']['dmn_models']), 1)
        self.assertEqual(wire['spec']['dmn_models'], wire['subprocess_specs']['child']['dmn_models'])
        self.assertEqual(next(iter(wire['spec']['dmn_models'].values()))['xml'], model_xml)
        with patch.object(models, '_read_model', wraps=models._read_model) as read:
            restored = codec.from_dict(wire)
            read.assert_called_once()
        other = restored.spec.task_specs['AlsoBase'].dmnEngine
        self.assertEqual(other.decision_table.decision_id, 'base')
        self.assertEqual(other.evaluate({'rating': 4}).value, [4])
        self.assertEqual(restored.spec.task_specs[task_id].dmnEngine.evaluate({'rating': 4}).value, report(4))
