# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

import unittest
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from lxml import etree

from SpiffWorkflow.bpmn.parser.ValidationException import ValidationException
from SpiffWorkflow.dmn.parser.BpmnDmnParser import BpmnDmnParser
from SpiffWorkflow.dmn.parser.xml import read_dmn_xml

from .StandardsDecisionTest import ADAPTERS, XML, ready


class DmnXmlTest(unittest.TestCase):
    def test_routing_and_pricing_examples_import(self):
        parser = BpmnDmnParser()
        for decision in ('routing', 'pricing'):
            with self.subTest(decision=decision):
                path = Path(__file__).parent / 'data' / 'bounded_feel' / (decision + '.dmn')
                parser.add_dmn_file(path)
                self.assertEqual(list(parser.get_dmn_model(decision).decisions), [decision])

    def test_versioned_mixed_model_runs_and_restores_the_selected_table(self):
        sibling = b'''<decision id="notes" name="Notes"><context><contextEntry>
          <variable name="answer"/><literalExpression><text>42</text></literalExpression>
        </contextEntry></context></decision>'''
        for date in (b'20191111', b'20211108', b'20230324', b'20240513'):
            with self.subTest(namespace=date):
                language = b'https://www.omg.org/spec/DMN/' + date + b'/FEEL/'
                source = XML.replace(b'20191111', date).replace(
                    b'<definitions ', b'<definitions expressionLanguage="' + language + b'" ', 1)
                source = source.replace(b'</definitions>', sibling + b'</definitions>')
                for adapter in ADAPTERS:
                    workflow, codec, _ = ready(adapter, source)
                    restored = codec.deserialize_json(codec.serialize_json(workflow))
                    for run in (workflow, restored):
                        run.do_engine_steps()
                        self.assertTrue(run.completed)
                        self.assertEqual(run.data['decision'], {'scores': [2, 9], 'keep': 7})

    def test_explicit_unknown_expression_language_remains_unsupported(self):
        parser = BpmnDmnParser()
        parser.add_dmn_str(XML.replace(b'<definitions ', b'<definitions expressionLanguage="urn:other" ', 1))
        with self.assertRaisesRegex(ValueError, 'Unsupported decision expression language'):
            parser.bind_dmn('scores', ('scores',))

    def test_file_stream_and_text_honor_source_encoding(self):
        source = XML.decode().replace('UTF-8', 'ISO-8859-1').replace('Scores', 'Café')
        encoded = source.encode('latin-1')
        self.assertEqual(read_dmn_xml(encoded).find('{*}decision').get('name'), 'Café')
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'test.dmn'
            path.write_bytes(encoded)
            for add, argument in (('add_dmn_file', path), ('add_dmn_io', BytesIO(encoded)),
                                  ('add_dmn_io', StringIO(source)), ('add_dmn_str', encoded)):
                parser = BpmnDmnParser()
                getattr(parser, add)(argument)
                self.assertEqual(parser.get_dmn_model('scores').get_name(), 'Café')

    def test_source_admission_precedes_registration(self):
        original = XML[XML.index(b'<definitions'):]
        invalid = original.replace(b'<decision ', b'<decision unexpected="private-marker" ', 1)
        bad_inputs = (
            (b'<', 'Invalid DMN XML'),
            (b'<!DOCTYPE definitions>' + original, 'DTD'),
            (b'<?xml-stylesheet href="urn:unused"?>' + original, 'stylesheet'),
            (original.replace(b'20191111/MODEL', b'unknown/MODEL'), 'namespace'),
            (original.replace(b'<decision ', b'<import name="x" namespace="urn:other" importType="urn:model"/><decision ', 1),
             'external resource'),
            (original.replace(b'<decision ', b'<include xmlns="http://www.w3.org/2001/XInclude"/><decision ', 1),
             'external resource'),
            (invalid, 'declared schema'),
        )
        parser = BpmnDmnParser()
        parser.add_dmn_str(original, 'model.dmn')
        expected = parser.get_dmn_model('scores')
        for source, reason in bad_inputs:
            for add in (parser.add_dmn_str, lambda s, f: parser.add_dmn_io(BytesIO(s), f)):
                with self.subTest(reason=reason), self.assertRaisesRegex(ValidationException, reason) as caught:
                    add(source, 'model.dmn')
                self.assertNotIn('private-marker', str(caught.exception))
                self.assertIs(parser.get_dmn_model('scores'), expected)

    def test_references_are_local_to_the_model(self):
        graph = (Path(__file__).parent / 'data' / 'decision_graph.dmn').read_bytes()
        for local in (b'#base', b'urn:review#base', b'review.dmn#base'):
            read_dmn_xml(graph.replace(b'urn:review#base', local), 'review.dmn')
        for target in (b'href="urn:another#base"', b'xml:base="urn:elsewhere" href="#base"'):
            with self.assertRaisesRegex(ValidationException, 'external resource'):
                read_dmn_xml(graph.replace(b'href="urn:review#base"', target), 'review.dmn')

    def test_schema_hints_never_select_the_validator(self):
        xml = XML.replace(b'<definitions ', b'<definitions xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
                          b'xsi:schemaLocation="urn:example urn:unused" ', 1)
        read_dmn_xml(xml)
        with self.assertRaisesRegex(ValidationException, 'declared schema'):
            read_dmn_xml(xml.replace(b'<decision ', b'<decision unexpected="yes" ', 1))

    def test_type_constraint_belongs_to_the_declared_version(self):
        source = (Path(__file__).parent / 'data' / 'constrained-type.dmn').read_bytes()
        for date in (b'20230324', b'20240513'):
            root = read_dmn_xml(source.replace(b'20240513', date))
            self.assertEqual(root.findtext('.//{*}typeConstraint/{*}text'), '[0..100]')
        for date in (b'20191111', b'20211108'):
            with self.assertRaisesRegex(ValidationException, 'declared schema'):
                read_dmn_xml(source.replace(b'20240513', date))
        parser = BpmnDmnParser()
        parser.add_dmn_xml(etree.fromstring(source))
        with self.assertRaisesRegex(ValidationException, 'requires a decision table'):
            parser.get_engine('ScoreDecision', None)
