# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

import unittest
from copy import deepcopy

from lxml import etree

from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn.exceptions import WorkflowTaskException
from SpiffWorkflow.bpmn.parser.ValidationException import ValidationException
from SpiffWorkflow.dmn.parser.BpmnDmnParser import BpmnDmnParser

from .StandardsDecisionTest import ADAPTERS, DATA, XML, bind, compound_table, ready


def table(policy, *, source=XML, reverse=False, defaults=()):
    root = etree.fromstring(source)
    decision = root.find('.//{*}decisionTable')
    if policy is None:
        del decision.attrib['hitPolicy']
    else:
        decision.set('hitPolicy', policy)
    if reverse:
        decision.extend(reversed(decision.findall('{*}rule')))
    for column, value in zip(decision.findall('{*}output'), defaults):
        namespace = etree.QName(column).namespace
        entry = etree.SubElement(column, etree.QName(namespace, 'defaultOutputEntry'))
        etree.SubElement(entry, etree.QName(namespace, 'text')).text = value
    return etree.tostring(root)


class SingleHitPolicyTest(unittest.TestCase):
    def test_first_uses_document_order_and_skips_unselected_outputs(self):
        self.assertEqual(bind(table('FIRST')).evaluate({'rating': 4}), (2, ('low',)))
        self.assertEqual(bind(table('FIRST', reverse=True)).evaluate({'rating': 4}), (9, ('high',)))
        invalid = XML.replace(b'>9<', b'>"wrong type"<')
        self.assertEqual(bind(table('FIRST', source=invalid)).evaluate({'rating': 4}).value, 2)

    def test_unique_with_or_without_explicit_policy(self):
        for policy in ('UNIQUE', None):
            with self.subTest(policy=policy):
                decision = bind(table(policy))
                self.assertEqual(decision.evaluate({'rating': 2}), (2, ('low',)))
                for output in (b'2', b'9', b'"wrong type"'):
                    xml = table(policy).replace(b'>2</text></outputEntry>', b'>' + output + b'</text></outputEntry>')
                    with self.assertRaisesRegex(ValueError, "UNIQUE rules 'low' and 'high' both match"):
                        bind(xml).evaluate({'rating': 4})

    def test_single_and_compound_defaults(self):
        for policy in ('FIRST', 'UNIQUE', None):
            with self.subTest(policy=policy):
                for defaults, expected in (((), None), (('rating',), 0)):
                    self.assertEqual(bind(table(policy, defaults=defaults)).evaluate({'rating': 0}), (expected, ()))
                for defaults, expected in (((), None), (('0',), None), (('0', '"none"'), {'score': 0, 'band': 'none'})):
                    decision = bind(table(policy, source=compound_table(), defaults=defaults))
                    self.assertEqual(decision.evaluate({'rating': 0}), (expected, ()))
                    self.assertEqual(decision.evaluate({'rating': 2}), ({'score': 2, 'band': 'low'}, ('low',)))

    def test_graph_passes_through_a_named_single_hit_result(self):
        graph = (DATA / 'decision_graph.dmn').read_bytes().replace(b'COLLECT', b'FIRST')
        column = b'<output typeRef="number"/>'
        graph = graph.replace(column, b'<output name="value" typeRef="number"/><output name="fixed"/>')
        entry = b'<outputEntry><text>rating</text></outputEntry>'
        graph = graph.replace(entry, entry + b'<outputEntry><text>true</text></outputEntry>')
        value = {'value': 4, 'fixed': True}
        self.assertEqual(bind(graph).evaluate({'rating': 4}).value, {'left': value, 'right': value})

    def test_both_adapters_write_once_or_leave_workflow_data_intact(self):
        for adapter in ADAPTERS:
            for policy, rating, defaults, expected in (
                ('FIRST', 4, (), 2), ('UNIQUE', 2, (), 2), (None, 0, (), None), ('FIRST', 0, ('7',), 7),
                ('UNIQUE', 4, (), 'overlap'), (None, 4, (), 'overlap'),
            ):
                with self.subTest(adapter=adapter[0].__name__, policy=policy, rating=rating):
                    wf, codec, _ = ready(adapter, table(policy, defaults=defaults))
                    for run in (wf, codec.deserialize_json(codec.serialize_json(wf))):
                        task = run.get_next_task(state=TaskState.READY)
                        task.data['rating'] = rating
                        if expected == 'overlap':
                            before = deepcopy(task.data)
                            with self.assertRaisesRegex(WorkflowTaskException, "UNIQUE rules 'low' and 'high'"):
                                task.run()
                            self.assertEqual(task.data, before)
                        else:
                            run.do_engine_steps()
                            self.assertEqual(run.data['decision'], {'scores': expected, 'keep': 7})
                            self.assertEqual(run.data['score'], [6])

    def test_legacy_admission_is_explicit_and_leaves_saved_execution_unchanged(self):
        def engine(xml):
            parser = BpmnDmnParser()
            parser.add_dmn_str(xml)
            return parser.get_engine('scores', None)

        for policy in (None, 'UNIQUE', 'COLLECT'):
            engine(table(policy)).check_support()
        for xml, message in (
            (table('FIRST'), 'legacy hit policy FIRST'), (table('PRIORITY'), 'legacy hit policy PRIORITY'),
            (table('ANY'), 'legacy hit policy ANY'),
            (XML.replace(b'COLLECT"', b'COLLECT" aggregation="COUNT"'), 'COLLECT COUNT'),
            (XML.replace(b'<definitions ', b'<definitions expressionLanguage="FEEL" '), 'Expected Python'),
            (XML.replace(b'<outputEntry>', b'<outputEntry expressionLanguage="other">'), 'Expected Python'),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                engine(xml).check_support()
        malformed = XML.replace(b'<outputEntry><text>9', b'<outputEntry expressionLanguage="urn:other"><text>if true then 9 else 0')
        with self.assertRaisesRegex(ValidationException, "declares 'urn:other'"):
            engine(malformed)
        wf, codec, _ = ready(ADAPTERS[0], table('PRIORITY'), standards=False)
        restored = codec.deserialize_json(codec.serialize_json(wf))
        restored.do_engine_steps()
        self.assertEqual(restored.data['score'], 2)
