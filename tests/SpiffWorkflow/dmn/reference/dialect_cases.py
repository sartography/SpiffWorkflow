# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Export the paired DMN 1.6 cases for the engine and Ed's installed worker."""

import json
from pathlib import Path


SOURCE = Path(__file__).resolve().parents[1] / 'data' / 'delivery_windows.dmn'
BFEEL = 'https://www.omg.org/spec/DMN/20240513/B-FEEL/'
FEEL = 'https://www.omg.org/spec/DMN/20240513/FEEL/'


def models():
    window = {'stamp': '2024-02-29T07:30:00-05:00', 'slots': [0, 2], 'confirmed': True}
    earlier = {'stamp': '2024-02-29T12:29:59Z', 'slots': [1], 'confirmed': None}
    cutoff = '2024-02-29T18:00:00+05:30'
    def typed(kind, value):
        return {'type': kind, 'value': value}
    def num(n):
        return typed('number', str(n))
    def truth(v):
        return typed('boolean', v) if v is not None else typed('null', None)
    selected = typed('context', {'stamp': typed('string', window['stamp']), 'slots': typed('list', [num(0), num(2)]),
                                 'confirmed': truth(True)})
    for language in (FEEL, BFEEL):
        business = language == BFEEL
        xml = SOURCE.read_text(encoding='utf-8').replace('id="dialects"', f'id="dialects" expressionLanguage="{language}"', 1)
        def result(rows, every, some):
            return typed('context', {
                'compatible': truth(False if business else None), 'total': num(4) if business else truth(None),
                'missing': truth(None), 'fallback': typed('time', '00:00:00+00:00') if business else truth(None),
                'cutoff': typed('date and time', cutoff), 'local time': typed('time', '18:00:00+05:30'), 'day': num(60),
                'precision': num(9007199254740993), 'eligible': typed('list', rows),
                'all confirmed': truth(every), 'any confirmed': truth(some),
            })
        yield {'decision': 'window', 'dialect': 'B-FEEL' if business else 'FEEL', 'xml': xml, 'resultFormat': 'typed',
               'budget': {'decision': 'after', 'input': {'Rows': [{'stamp': earlier['stamp']}] * 8, 'Cutoff': cutoff},
                          'limit': 40, 'expected': False},
               'cases': [
                   {'name': 'equal instants, duplicates and a missing confirmation', 'input': {'Rows': [earlier, window, window], 'Cutoff': cutoff},
                    'expected': result([selected, selected], False if business else None, True)},
                   {'name': 'empty collection', 'input': {'Rows': [], 'Cutoff': cutoff}, 'expected': result([], True, False)},
                   {'name': 'invalid typed input', 'input': {'Rows': [], 'Cutoff': 'bad'}, 'error': 'Invalid date and time input'},
               ]}


if __name__ == '__main__':
    print(json.dumps(list(models())))
