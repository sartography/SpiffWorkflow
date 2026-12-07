# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Compare selected original TCK decisions and the local boxed quote."""

import argparse
import json
from pathlib import Path


def models(tck):
    examples = [
        ('compliance-level-2/0100-feel-constants', [('d_Decision1', True), ('d_Decision2', False)]),
        ('compliance-level-3/1146-feel-context-put-function', [('_context01', {'a': 1}), ('_nestedContext01', {'a': {'b': 1}})]),
        ('compliance-level-3/1150-boxed-conditional', [('_decision001', 'then'), ('_decision002', 'else')]),
        ('compliance-level-3/1151-boxed-filter', [('_decision001', [3, 4, 5]), ('_decision002', [])]),
        ('compliance-level-3/1152-boxed-for', [('_decision001', [2, 4, 6, 8, 10]), ('_decision002', [])]),
        ('compliance-level-3/1153-boxed-some', [('_decision001', True), ('_decision002', False), ('_decision007', False)]),
        ('compliance-level-3/1154-boxed-every', [('_decision001', True), ('_decision002', False), ('_decision007', True)]),
    ]
    for path, decisions in examples:
        directory = tck / path
        xml = (directory / (directory.name + '.dmn')).read_text(encoding='utf-8')
        for decision, expected in decisions:
            yield {'decision': decision, 'xml': xml, 'cases': [{'name': decision, 'input': {}, 'expected': expected}]}
    quote = Path(__file__).resolve().parents[1] / 'data/boxed_quote.dmn'
    expected = {'amount': 0.27, 'due': '2026-12-07', 'items': [0.27, None, 0.27],
                'offers': [{'label': 'regular', 'cost': 0.27}, {'label': 'sample', 'cost': 0}]}
    yield {'decision': 'quote', 'xml': quote.read_text(encoding='utf-8'),
           'cases': [{'name': 'boxed quote', 'input': {}, 'expected': expected}]}
    pricing = quote.with_name('reusable_fee.dmn')
    yield {'decision': 'quote', 'xml': pricing.read_text(encoding='utf-8'), 'cases': [
        {'name': 'two calls to Line fee', 'input': {'Amounts': [4, -2, 0, 4, 3]}, 'expected': {'one': 8, 'many': [12, 0, 12, 9]}},
        {'name': 'empty fees', 'input': {'Amounts': []}, 'expected': {'one': 8, 'many': []}},
    ]}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tck', type=Path, help='pinned TCK TestCases directory')
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    if args.check:
        from SpiffWorkflow.dmn.parser.BpmnDmnParser import BpmnDmnParser
        for model in models(args.tck):
            dmn = BpmnDmnParser()
            dmn.add_dmn_str(model['xml'])
            decision = dmn.bind_dmn(model['decision'], ('result',))
            for row in model['cases']:
                value = decision.evaluate(row['input']).value
                if value != row['expected']:
                    raise AssertionError(f"{row['name']}: got {value!r}")
    else:
        print(json.dumps(list(models(args.tck))))
