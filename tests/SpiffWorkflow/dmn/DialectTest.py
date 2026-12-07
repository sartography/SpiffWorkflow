# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

import unittest
from unittest.mock import patch
from xml.sax.saxutils import escape

from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn.exceptions import WorkflowTaskException

from .BoxedExpressionTest import literal, model
from .DecisionGraphTest import load
from .StandardsDecisionTest import ADAPTERS, PATH, XML, ready
from .reference.dialect_cases import BFEEL, FEEL, models


def declared(xml, language):
    if language is None:
        return xml
    return xml.replace(b'<definitions ', f'<definitions expressionLanguage="{language}" '.encode(), 1)


def decision(expression, language=None, result_format='json'):
    xml = declared(model(literal(escape(expression))), language)
    return load(xml).bind_dmn('box', PATH, result_format=result_format)


class DialectTest(unittest.TestCase):
    def test_declared_dialect_in_both_adapters_and_cold_restore(self):
        for fixture in models():
            for adapter in ADAPTERS:
                for row in fixture['cases']:
                    with self.subTest(dialect=fixture['dialect'], case=row['name'], adapter=adapter[0].__name__):
                        wf, codec, _ = ready(adapter, fixture['xml'].encode(), decision_id='window', result_format='typed')
                        wf.get_next_task(state=TaskState.READY).set_data(**row['input'])
                        for run in (wf, codec.deserialize_json(codec.serialize_json(wf))):
                            task = run.get_next_task(state=TaskState.READY)
                            self.assertEqual(task.task_spec.dmnEngine.expression_language, fixture['dialect'])
                            if 'error' in row:
                                with self.assertRaisesRegex(WorkflowTaskException, row['error']):
                                    task.run()
                                self.assertEqual(task.data['decision'], {'scores': [6], 'keep': 7})
                            else:
                                run.do_engine_steps()
                                self.assertEqual(run.data['decision'], {'scores': row['expected'], 'keep': 7})

    def test_omg_dialect_examples_and_temporal_boundaries(self):
        for expr, standard, business in (
                ('"a" != 1', None, True), ('null >= 1', None, False), ('not("a")', None, False),
                ('true and "x"', None, False), ('false or null', None, False), ('null = null', True, True),
                ('"a" in [1..100]', None, False), ('sum([])', None, 0), ('sum([1,"1",3])', None, 4),
                ('1 + null', None, 1), ('null - 6', None, -6), ('22 * "a"', None, 0),
                ('duration("P1Y") * null', None, 'P0M'),
                ('duration("PT1.25S") * 2', 'PT2.5S', 'PT2.5S'),
                ('string(null)', None, ''), ('date(null)', None, '1970-01-01'),
                ('date and time("bad")', None, '1970-01-01T00:00:00+00:00'), ('duration("bad")', None, 'P0M'),
                ('time("12:00:00+14:01")', None, '00:00:00+00:00'),
                ('day of year("bad")', None, 0), ('day of week("bad")', None, ''),
                ('day of week(date(2024, 2, 29))', 'Thursday', 'Thursday'),
                ('week of year(date("2005-01-01"))', 53, 53),
                ('date and time(date("2024-02-29"), time(23, 59, 59.123456), "+05:30")',
                 '2024-02-29T23:59:59.123456+05:30', '2024-02-29T23:59:59.123456+05:30'),
                ('time("23:59:00-03:00") + duration("PT2M")', '00:01:00-03:00', '00:01:00-03:00'),
                ('time("17:30:00+05:30") = time("12:00:00Z")', True, True),
                ('some x in [1,2], y in [3,4] satisfies x * y = 8', True, True),
                ('every n in [true, null] satisfies n', None, False),
                ('some n in [] satisfies not(n)', False, False), ('every n in [] satisfies n', True, True)):
            for lang, expected in ((None, standard), (FEEL, standard), (BFEEL, business)):
                with self.subTest(expr=expr, language=lang):
                    self.assertEqual(decision(expr, lang).evaluate({}).value, expected)
        with self.assertRaisesRegex(ValueError, 'Unsupported decision expression language'):
            decision('1', 'urn:example:B-FEEL')
        for lang in (None, FEEL):
            with self.assertRaisesRegex(ValueError, 'two strings'):
                decision('"minutes: " + 5', lang).evaluate({})
        self.assertEqual(decision('"minutes: " + 5', BFEEL).evaluate({}).value, 'minutes: 5')

    def test_local_language_declarations_and_functions(self):
        for base, override, expected in ((FEEL, BFEEL, False), (BFEEL, FEEL, None)):
            attrs = f'expressionLanguage="{override}"'
            xml = declared(model('<context><contextEntry><variable name="f"/>'
                                 + literal('function(x) not(x)', attrs) + '</contextEntry><contextEntry>'
                                 + literal('f(null)') + '</contextEntry></context>'), base)
            self.assertIs(load(xml).bind_dmn('box', PATH).evaluate({}).value, expected)
        for base, override, expected in ((FEEL, BFEEL, [False]), (BFEEL, FEEL, [None])):
            xml = declared(XML.replace(b'&gt;= 2', b'!= "x"').replace(b'&gt; 3', b'999'), base)
            # Select the rule with a B-FEEL unary inequality and run its output in the other language.
            xml = xml.replace(b'<inputEntry', f'<inputEntry expressionLanguage="{BFEEL}"'.encode())
            xml = xml.replace(b'<outputEntry', f'<outputEntry expressionLanguage="{override}"'.encode())
            xml = xml.replace(b'name="score" typeRef="number"', b'name="score"').replace(b'<text>2</text>', b'<text>not(null)</text>')
            self.assertEqual(load(xml).bind_dmn('scores', PATH).evaluate({'rating': 3}).value, expected)

    def test_table_column_dialects_and_no_hit_sum(self):
        table = f'''<decisionTable hitPolicy="FIRST">
          <input><inputExpression><text>not(null)</text></inputExpression></input>
          <input><inputExpression expressionLanguage="{BFEEL}"><text>not(null)</text></inputExpression></input>
          <output name="value"><defaultOutputEntry expressionLanguage="{BFEEL}"><text>not(null)</text></defaultOutputEntry></output>
          <rule><inputEntry><text>null</text></inputEntry><inputEntry><text>false</text></inputEntry>
          <outputEntry><text>7</text></outputEntry></rule></decisionTable>'''
        self.assertEqual(load(model(table)).bind_dmn('box', PATH).evaluate({}).value, 7)
        self.assertIs(load(model(table.replace('<text>false</text>', '<text>true</text>')))
                      .bind_dmn('box', PATH).evaluate({}).value, False)
        for lang, expected in ((FEEL, None), (BFEEL, 2)):
            xml = declared(XML.replace(b'hitPolicy="COLLECT"', b'hitPolicy="COLLECT" aggregation="SUM"')
                           .replace(b'<text>9</text>', b'<text>null</text>'), lang)
            bound = load(xml).bind_dmn('scores', PATH)
            self.assertEqual(bound.evaluate({'rating': 4}).value, expected)
            self.assertIsNone(bound.evaluate({'rating': 0}).value)

    def test_bfeel_xml_requires_a_standards_binding(self):
        for xml in (declared(XML, BFEEL), XML.replace(b'<outputEntry>', f'<outputEntry expressionLanguage="{BFEEL}">'.encode())):
            for adapter in ADAPTERS:
                with self.subTest(adapter=adapter[0].__name__), self.assertRaisesRegex(Exception, 'approved standards binding'):
                    ready(adapter, xml, standards=False)

    def test_temporal_and_collection_operations_use_the_callers_budget(self):
        for fixture in models():
            case = fixture['budget']
            bound = load(fixture['xml'].encode()).bind_dmn(case['decision'], PATH)
            with patch('SpiffWorkflow.dmn.engine.standards._WORK_LIMIT', case['limit']), self.assertRaisesRegex(ValueError, 'work limit'):
                bound.evaluate(case['input'])
            self.assertEqual(bound.evaluate(case['input']).value, case['expected'])
        rows = list(range(8))
        expressions = ('some x in Rows satisfies day of year(date(2024, 1, x + 1)) > 30',
                       'every x in Rows satisfies time(12, 30, x) < time("23:59:59")')
        for lang in (FEEL, BFEEL):
            for expr in expressions:
                ref = '<informationRequirement><requiredInput href="#rows"/></informationRequirement>'
                xml = declared(model(ref + literal(escape(expr))), lang).replace(
                    b'<decision ', b'<inputData id="rows" name="Rows"><variable name="Rows" typeRef="list"/></inputData><decision ', 1)
                bound = load(xml).bind_dmn('box', PATH)
                self.assertIsInstance(bound.evaluate({'Rows': rows}).value, bool)
                with patch('SpiffWorkflow.dmn.engine.standards._WORK_LIMIT', 32), self.assertRaisesRegex(ValueError, 'work limit'):
                    bound.evaluate({'Rows': rows})
                with self.assertRaisesRegex(ValueError, 'cancelled'):
                    load(xml).bind_dmn('box', PATH, cancelled=lambda: True).evaluate({'Rows': rows})

    def test_json_boundaries_in_both_dialects(self):
        for lang in (FEEL, BFEEL):
            for text in ('9007199254740992', '0.1234567890123456789012345678901234'):
                with self.subTest(lang=lang, text=text):
                    self.assertEqual(decision(text, lang, 'typed').evaluate({}).value, {'type': 'number', 'value': text})
                    with self.assertRaisesRegex(ValueError, 'precision'):
                        decision(text, lang).evaluate({})
            self.assertEqual(decision('9007199254740991', lang).evaluate({}).value, 9007199254740991)
