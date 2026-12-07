# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Join original TCK case identities, observed product scores and published scoreboard rows."""

import argparse
from collections import Counter, defaultdict
import csv
import gzip
import io
import json
from pathlib import Path

from lxml import etree, html

PIN = 'ce9dbb4fd378cd5e07f38282dd32ad253b22d940'
STATES = ('passed', 'failed', 'unsupported', 'unrun')
SCORES = ('nativeRead', 'nativeExecution', 'edRead', 'edCaseImport', 'edExecution', 'trisotech', 'kie')


def _load(path):
    records = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        row = json.loads(line)
        key = row['path'], row['id']
        if key in records:
            raise ValueError(f'Duplicate case {key}')
        records[key] = row
    return records


def _scoreboard(tck, filename):
    """Use the exhaustive case table. The feature-label tables repeat cases."""
    doc = html.parse(str(tck / 'docs' / filename))
    tables = [t for t in doc.xpath('//table') if len(t.xpath('./tbody/tr/td/span[@title]')) == 3437]
    table, = tables
    values = {}
    states = {'Succeeded': 'passed', 'Failed': 'failed', 'Missing': 'unrun', 'Skipped': 'unsupported',
              'Unsupported': 'unsupported'}
    for row in table.xpath('./tbody/tr[td/span[@title]]'):
        for field in row.xpath('./td[@rowspan and @class="text-nowrap"]'):
            text = field.text_content().strip()
            if text.startswith('compliance-level-'):
                level = text
            else:
                suite = text
        ident, = row.xpath('./td[@class="text-nowrap" and not(@rowspan)]/text()')
        score, = row.xpath('./td/span/@title')
        key = level, suite, ident.strip()
        if key in values:
            raise ValueError(f'Duplicate scoreboard entry {key}')
        values[key] = [states[score], '' if score == 'Succeeded' else score]
    return values


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ('tck', 'native', 'ed', 'out'):
        cli.add_argument(arg, type=Path)
    args = cli.parse_args()
    native, ed = _load(args.native), _load(args.ed)
    comparators = [_scoreboard(args.tck, n) for n in ('detail_Trisotech Digital Enterprise Suite_13.2.0.html',
                                                       'detail_Apache KIE Drools_10.2.0.html')]
    families, totals, gaps = defaultdict(list), defaultdict(Counter), defaultdict(Counter)
    scored = []
    for source in sorted(args.tck.glob('TestCases/compliance-level-*/*/*-test-*.xml')):
        rel = source.relative_to(args.tck).as_posix()
        root = etree.parse(str(source)).getroot()
        for case in root.findall('{*}testCase'):
            ident = case.get('id')
            n, e = native.pop((rel, ident)), ed.pop((rel, ident))
            upstream = (source.parent.parent.name, source.stem, ident)
            scores = [n['read'], n['execution'], e['read'], e['caseImport'], e['execution'],
                      *(vendor.pop(upstream) for vendor in comparators)]
            row = dict(path=rel, id=ident, line=case.sourceline, model=root.findtext('{*}modelName'),
                       scores=dict(zip(SCORES, scores)))
            families[(source.parent.parent.name, source.parent.name)].append(row)
            scored.append(row)
    if len(scored) != 3437 or len(families) != 150 or native or ed or any(comparators):
        raise ValueError('Incomplete corpus or unmatched product results')
    args.out.mkdir(exist_ok=True, parents=True)
    with (args.out / 'dmn-families.tsv').open('w', newline='', encoding='utf-8') as stream:
        report = csv.writer(stream, delimiter='\t', lineterminator='\n')
        report.writerow(['level', 'family', 'measurement', 'total', *STATES, 'first incomplete case',
                         'observed result', 'original test and expected result'])
        for (level, family), rows in families.items():
            for surface in SCORES:
                counts = Counter(r['scores'][surface][0] for r in rows)
                if counts.keys() - set(STATES) or sum(counts.values()) != len(rows):
                    raise ValueError(f'Unknown score for {family}')
                totals[surface].update(counts)
                gaps[surface]['incomplete' if counts['passed'] != len(rows) else 'complete'] += 1
                if counts['failed'] or counts['unsupported']:
                    gaps[surface]['observed'] += 1
                first = next((r for state in ('failed', 'unsupported', 'unrun') for r in rows
                              if r['scores'][surface][0] == state), None)
                witness = ['', '', f'https://github.com/dmn-tck/tck/tree/{PIN}/TestCases/{level}/{family}']
                if first:
                    state, detail = first['scores'][surface]
                    witness = [first['id'], f'{state}: {detail}',
                               f"https://github.com/dmn-tck/tck/blob/{PIN}/{first['path']}#L{first['line']}"]
                report.writerow([level, family, surface, len(rows), *(counts[s] for s in STATES), *witness])
    # Fix file-name and time metadata so identical evidence produces identical downloads.
    with (args.out / 'dmn-cases.jsonl.gz').open('wb') as out:
        with gzip.GzipFile(filename='', fileobj=out, mode='wb', mtime=0) as zipped:
            with io.TextIOWrapper(zipped, encoding='utf-8', newline='\n') as stream:
                for row in scored:
                    stream.write(json.dumps(row, separators=(',', ':'), ensure_ascii=False) + '\n')
    for name in SCORES:
        print(name, *(totals[name][s] for s in STATES), dict(gaps[name]))


if __name__ == '__main__':
    main()
