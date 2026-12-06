# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Export the invoice pilots and the hit-policy matrix for Ed's browser tests."""

import argparse
import json
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / 'data/policy_pilots'

# Expected outputs for one row, two equal rows, and all three rows before and after the edit.
OVERLAP = {'error': 'both match'}
DISAGREE = {'error': 'same output'}
MATRIX = {
    'UNIQUE': (20, OVERLAP, OVERLAP, OVERLAP),
    'FIRST': (20, 20, 20, 20),
    'ANY': (20, 20, DISAGREE, DISAGREE),
    'PRIORITY': (20, 20, 20, 30),
    'RULE ORDER': ([20], [20, 20], [20, 10, 20], [20, 30, 20]),
    'OUTPUT ORDER': ([20], [20, 20], [20, 20, 10], [30, 20, 20]),
    'COLLECT': ([20], [20, 20], [20, 10, 20], [20, 30, 20]),
    'SUM': (20, 40, 50, 70),
    'COUNT': (1, 2, 3, 3),
    'MIN': (20, 20, 10, 20),
    'MAX': (20, 20, 20, 30),
}


def pilots():
    for model in json.loads((DATA / 'cases.json').read_text(encoding='utf-8')):
        yield dict(model, xml=(DATA / (model['decision'] + '.dmn')).read_text(encoding='utf-8'))


def matrix(policies):
    source = (DATA / 'fees.dmn').read_text(encoding='utf-8')
    for name in policies:
        policy = f'hitPolicy="COLLECT" aggregation="{name}"' if name in ('SUM', 'COUNT', 'MIN', 'MAX') else f'hitPolicy="{name}"'
        one, tied, before, after = MATRIX[name]
        cases = [
            {'name': label, 'input': {'units': units}, 'before': old, 'after': new}
            for units, label, old, new in (
                (0, 'No match', None, None), (1, 'One row', one, one),
                (2, 'Equal outputs', tied, tied), (3, 'All rows', before, after))
        ]
        model = {'decision': 'fees', 'name': name, 'xml': source.replace('hitPolicy="FIRST"', policy),
                 'cell': 'serviceFee', 'before': '10', 'after': '30', 'unordered': name == 'COLLECT', 'cases': cases}
        yield model
        if name in ('PRIORITY', 'SUM'):
            edit, error = ('40', 'outside its allowed values') if name == 'PRIORITY' else ('"bad"', 'FEEL value or type')
            yield dict(model, name=f'{name} invalid output', after=edit, cases=[
                {'name': 'Reject the edited fee', 'input': {'units': 3}, 'before': before, 'after': {'error': error}},
            ])
        if name in ('PRIORITY', 'OUTPUT ORDER'):
            desks = (DATA / 'desks.dmn').read_text(encoding='utf-8').replace('hitPolicy="PRIORITY"', policy)
            accounts = {'rank': 20, 'desk': 'Accounts'}
            quality = {'rank': 20, 'desk': 'Quality'}
            promoted = {'rank': 30, 'desk': 'Quality'}
            yield {'decision': 'desks', 'name': f'{name} tied rows', 'xml': desks, 'cell': 'qualityRank',
                   'before': '20', 'after': '30', 'cases': [{
                       'name': 'Two desks with different names', 'input': {'units': 1},
                       'before': accounts if name == 'PRIORITY' else [accounts, quality],
                       'after': promoted if name == 'PRIORITY' else [promoted, accounts],
                   }]}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--policies', nargs='*', choices=MATRIX, default=list(MATRIX),
                        help='include the pilots and these matrix rows (default: all rows)')
    args = parser.parse_args()
    print(json.dumps([*pilots(), *matrix(args.policies)]))
