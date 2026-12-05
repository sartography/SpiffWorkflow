# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Read the three pinned PRIORITY and ANY suites without changing their DMN."""

import argparse
import json
import sys
from pathlib import Path
from xml.etree import ElementTree

SUITES = ('0006-simpletable-P1', '0117-multi-any-hitpolicy', '0118-multi-priority-hitpolicy')
XSI_TYPE = '{http://www.w3.org/2001/XMLSchema-instance}type'


def case_value(node):
    value = node.find('{*}value')
    if value is None:
        return {item.attrib['name']: case_value(item) for item in node.findall('{*}component')}
    kind = value.attrib[XSI_TYPE].split(':')[-1]
    if kind == 'string':
        return value.text
    if kind in ('decimal', 'boolean'):
        return json.loads(value.text)
    raise ValueError(f'Unknown TCK value type {kind!r}')


def same_value(actual, expected):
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
        yield {'decision': decision.attrib['id'], 'xml': xml, 'cases': rows}
    yield from offer_models()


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
    yield {'decision': 'agree', 'xml': xml, 'cases': [
        case('different annotations give one result', 2, {'route': 'allow', 'detail': 1}),
        {'name': 'number and boolean outputs conflict', 'input': {'rating': 3}, 'error': 'same output'},
    ]}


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
                    if 'error' in case or not same_value(actual, case['expected']):
                        raise AssertionError(f"{case['name']}: got {actual!r}")
                count += 1
        print(f'{count} PRIORITY and ANY cases passed')
    else:
        json.dump(list(models(args.directory)), sys.stdout)
