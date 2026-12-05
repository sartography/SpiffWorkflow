# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Print the shared FEEL cases as JSON, or run them against SpiffWorkflow with unittest."""

import json
import sys
import unittest
from decimal import Decimal
from pathlib import Path
from xml.sax.saxutils import escape

DATA = Path(__file__).resolve().parents[1] / 'data' / 'bounded_feel'


def models():
    data = json.loads((DATA / 'cases.json').read_text(encoding='utf-8'))
    for decision in ('routing', 'pricing'):
        xml = (DATA / (decision + '.dmn')).read_text(encoding='utf-8')
        yield {'decision': decision, 'xml': xml, 'cases': data[decision]}

    # Use the upstream literal as a table cell. Boxed decisions have their own tests.
    for row in data['tck']:
        xml = f'''<definitions xmlns="https://www.omg.org/spec/DMN/20191111/MODEL/"
              id="sampleModel" name="Sample" namespace="urn:spiff:test:feel">
          <inputData id="controlInput" name="control"><variable name="control" typeRef="number"/></inputData>
          <decision id="sample" name="Sample"><variable name="Sample"/>
            <informationRequirement><requiredInput href="#controlInput"/></informationRequirement>
            <decisionTable id="sampleTable" hitPolicy="COLLECT">
              <input><inputExpression typeRef="number"><text>control</text></inputExpression></input>
              <output name="result"/>
              <rule id="match"><inputEntry><text>-</text></inputEntry>
                <outputEntry><text>{escape(row['expression'])}</text></outputEntry></rule>
            </decisionTable>
          </decision></definitions>'''
        yield {'decision': 'sample', 'xml': xml, 'cases': [{
            'name': row['suite'] + '/' + row['decision'], 'input': {'control': 1}, 'expected': [row['expected']],
        }]}


class BoundedFeelCases(unittest.TestCase):

    def test_models(self):
        from SpiffWorkflow.dmn.parser.BpmnDmnParser import BpmnDmnParser

        for model in models():
            with self.subTest(model=model['decision'], first_case=model['cases'][0]['name']):
                parser = BpmnDmnParser()
                parser.add_dmn_str(model['xml'].encode())
                decision = parser.bind_dmn(model['decision'], ('result',))
                for case in model['cases']:
                    with self.subTest(case=case['name']):
                        result = decision.evaluate(case['input']).value
                        if case['expected'] is None:
                            self.assertIsNone(result)
                            continue
                        self.assertIsInstance(result, list)
                        self.assertEqual(len(result), len(case['expected']))
                        for value, expected in zip(result, case['expected']):
                            if type(expected) in (int, float):
                                self.assertIn(type(value), (int, float, Decimal))
                                self.assertEqual(Decimal(str(value)), Decimal(str(expected)))
                            else:
                                self.assertIs(type(value), type(expected))
                                self.assertEqual(value, expected)


if __name__ == '__main__':
    json.dump(list(models()), sys.stdout)
