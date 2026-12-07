# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Export the pinned hit policy suites and the project's examples."""

import argparse
import json
import sys
from pathlib import Path
from xml.etree import ElementTree

SUITES = ('0006-simpletable-P1', '0109-ruleOrder-hitpolicy', '0110-outputOrder-hitpolicy',
          '0112-ruleOrder-hitpolicy-singleinoutcol', '0113-outputOrder-hitpolicy-singleinoutcol',
          '0114-min-collect-hitpolicy', '0115-sum-collect-hitpolicy', '0116-count-collect-hitpolicy',
          '0117-multi-any-hitpolicy', '0118-multi-priority-hitpolicy', '0119-multi-collect-hitpolicy')
XSI_TYPE = '{http://www.w3.org/2001/XMLSchema-instance}type'


def case_value(node):
    items = node.find('{*}list')
    if items is not None:
        return [case_value(item) for item in items.findall('{*}item')]
    value = node.find('{*}value')
    if value is None:
        return {item.attrib['name']: case_value(item) for item in node.findall('{*}component')}
    kind = value.attrib[XSI_TYPE].split(':')[-1]
    if kind == 'string':
        return value.text
    if kind in ('decimal', 'boolean'):
        return json.loads(value.text)
    raise ValueError(f'Unknown TCK value type {kind!r}')


def same_value(actual, expected, unordered=False):
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return False
        if unordered:
            return all(sum(same_value(item, target) for item in actual) ==
                       sum(same_value(item, target) for item in expected) for target in expected)
        return all(same_value(left, right) for left, right in zip(actual, expected))
    if isinstance(expected, dict):
        return (isinstance(actual, dict) and actual.keys() == expected.keys() and
                all(same_value(actual[key], value) for key, value in expected.items()))
    # Python considers True equal to 1. The DMN outputs retain their types.
    return isinstance(actual, bool) == isinstance(expected, bool) and actual == expected


def models(root):
    for suite in SUITES:
        directory = root / suite
        cases = ElementTree.parse(directory / (suite + '-test-01.xml'))
        xml = (directory / cases.findtext('{*}modelName')).read_bytes().decode('utf-8')
        decision = ElementTree.fromstring(xml).find('{*}decision')
        rows = []
        for case in cases.findall('{*}testCase'):
            expected = case.find('{*}resultNode')
            assert expected.attrib['name'] == decision.attrib['name']
            inputs = {node.attrib['name']: case_value(node) for node in case.findall('{*}inputNode')}
            rows.append({'name': suite + '/' + case.attrib['id'], 'input': inputs,
                         'expected': case_value(expected.find('{*}expected'))})
        table = decision.find('{*}decisionTable')
        yield {'decision': decision.attrib['id'], 'xml': xml, 'cases': rows,
               'unordered': table.get('hitPolicy') == 'COLLECT' and table.get('aggregation') is None}
    yield from offer_models()
    yield from fee_models()


def offer_models():
    xml = (Path(__file__).resolve().parents[1] / 'data/policy_offers.dmn').read_text(encoding='utf-8')

    def case(name, rating, expected):
        return {'name': name, 'input': {'rating': rating}, 'expected': expected}

    allow = {'route': 'allow', 'level': 2, 'note': 'first'}
    review = {'route': 'review', 'level': 1, 'note': 'second'}
    expedite = {'route': 'review', 'level': 2, 'note': 'third'}
    yield {'decision': 'rank', 'xml': xml, 'cases': [
        case('leftmost ranked column wins', 2, review),
        case('next ranked column breaks a tie', 3, expedite),
        case('unranked note stays with the first tied row', 4, expedite),
    ]}
    edited = xml.replace('"review", "allow"', '"allow", "review"')
    yield {'decision': 'rank', 'xml': edited, 'cases': [case('editing the rank changes the winner', 4, allow)]}
    yield {'decision': 'rank', 'xml': xml.replace('PRIORITY', 'OUTPUT ORDER'), 'cases': [
        case('OUTPUT ORDER keeps unranked fields on tied rows', 4,
             [expedite, dict(expedite, note='fourth'), review, allow]),
        case('OUTPUT ORDER with no matches', 0, None),
    ]}
    yield {'decision': 'agree', 'xml': xml, 'cases': [
        case('different annotations give one result', 2, {'route': 'allow', 'detail': 1}),
        {'name': 'number and boolean outputs conflict', 'input': {'rating': 3}, 'error': 'same output'},
    ]}


def fee_models():
    xml = (Path(__file__).resolve().parents[1] / 'data/multi_hit_fees.dmn').read_text(encoding='utf-8')
    booking, service = {'fee': 'booking', 'amount': 20}, {'fee': 'service', 'amount': 10}
    lines = [booking, service, booking]

    def case(name, rate, expected, **kwargs):
        return {'name': name, 'input': {'rate': rate}, 'expected': expected, **kwargs}

    variants = [
        ('lines', xml, False, [case('RULE ORDER keeps duplicate fee lines', 1, lines),
                               case('RULE ORDER with no matches', 0, None)]),
        ('lines', xml.replace('RULE ORDER', 'COLLECT'), True, [case('COLLECT keeps duplicate fee lines', 1, lines),
                                                               case('COLLECT with no matches', 0, None, kie_expected=[])]),
        ('fees', xml, False, [case('SUM counts both booking fees', 1, 50), case('SUM uses decimal amounts', 0.007, 0.35),
                              case('SUM with no matches', 0, None)]),
        ('fees', xml.replace('aggregation="SUM"', 'aggregation="COUNT"'), False,
         [case('COUNT counts both booking fees', 1, 3, kie_expected=2),
          case('COUNT with no matches', 0, None, kie_expected=0)]),
    ]
    for operator, expected in (('MIN', 0.07), ('MAX', 0.14)):
        source = xml.replace('aggregation="SUM"', f'aggregation="{operator}"')
        variants.append(('fees', source, False,
                         [case(f'{operator} selects a decimal fee', 0.007, expected),
                          case(f'{operator} with no matches', 0, None)]))
        source = source.replace('<output name="amount" typeRef="number"/>',
                                '<output name="amount" typeRef="number"><defaultOutputEntry><text>7</text></defaultOutputEntry></output>')
        for operand in ('20 * rate', '10 * rate'):
            yield {'decision': 'fees', 'xml': source.replace(operand, 'null'), 'cases': [
                case(f'{operator} with null in place of {operand}', 0.8, None, kie_error='Error invoking decision table')
            ]}
    for decision, source, unordered, cases in variants:
        yield {'decision': decision, 'xml': source, 'unordered': unordered, 'cases': cases}
        for column, value in (('name="fee" typeRef="string"', '"none"'), ('name="amount" typeRef="number"', '7')):
            source = source.replace(f'<output {column}/>',
                                    f'<output {column}><defaultOutputEntry><text>{value}</text></defaultOutputEntry></output>')
        default = {'fee': 'none', 'amount': 7} if decision == 'lines' else 7
        yield {'decision': decision, 'xml': source,
               'cases': [case(cases[-1]['name'] + ' and a declared default', 0, default)]}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, help="TCK TestCases/compliance-level-2 directory")
    parser.add_argument('--check', action='store_true', help="run the cases against SpiffWorkflow")
    args = parser.parse_args()
    if args.check:
        from SpiffWorkflow.dmn.parser.BpmnDmnParser import BpmnDmnParser

        count = 0
        for model in models(args.directory):
            dmn = BpmnDmnParser()
            dmn.add_dmn_str(model['xml'].encode('utf-8'))
            decision = dmn.bind_dmn(model['decision'], ('result',))
            for case in model['cases']:
                try:
                    actual = decision.evaluate(case['input']).value
                except ValueError as exc:
                    if 'error' not in case or case['error'] not in str(exc):
                        raise
                else:
                    if 'error' in case or not same_value(actual, case['expected'], model.get('unordered', False)):
                        raise AssertionError(f"{case['name']}: got {actual!r}")
                count += 1
        print(f'{count} hit policy cases passed')
    else:
        json.dump(list(models(args.directory)), sys.stdout)
