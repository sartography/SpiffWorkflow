# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Export pinned TCK cases and the two pricing catalogs used for service replay."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from xml.etree import ElementTree as ET

from .policy_cases import case_value

DATA = Path(__file__).resolve().parents[1] / 'data' / 'named_services'
XSI_NIL = '{http://www.w3.org/2001/XMLSchema-instance}nil'


def pricing(version):
    total = {'v1': '0.31', 'v2': '0.46'}[version]
    return {
        'root': 'services.dmn',
        'files': {p.name: p.read_text(encoding='utf-8') for p in
                  (DATA / 'services.dmn', DATA / version / 'prices.dmn', DATA / 'fees.dmn')},
        'cases': [
            {'name': f'{version} quote', 'service': 'Quote service', 'id': 'urn:example:pricing#quoteService', 'input': {'Units': 3},
             'expected': {'Total': {'type': 'number', 'value': total},
                          'Due': {'type': 'date', 'value': '2026-12-14'}}},
            {'name': f'{version} fee', 'service': 'Fee service', 'id': 'urn:example:pricing#feeService', 'input': {'Units': 3},
             'expected': {'Fee': {'type': 'number', 'value': '0.12'}}},
        ],
    }


def tck_value(node):
    value = node.find('{*}value')
    if value is not None and value.get(XSI_NIL) == 'true':
        return None
    return case_value(node)


def tck_group(directory, selected, imports=()):
    tests = ET.parse(directory / f'{directory.name}-test-01.xml')
    root = tests.findtext('{*}modelName')
    files = {name: (directory / name).read_text(encoding='utf-8') for name in (root, *imports)}
    definitions = ET.fromstring(files[root])
    decisions = {d.attrib['name']: d.attrib['id'] for d in definitions.findall('{*}decision')}
    cases = {node.attrib['id']: node for node in tests.findall('{*}testCase')}
    rows = []
    for ident in selected:
        case = cases[ident]
        row = {'name': f'{directory.name}/{ident}', 'input': {
            n.attrib['name']: tck_value(n) for n in case.findall('{*}inputNode')}}
        outputs = case.findall('{*}resultNode')
        if case.get('type') == 'decisionService':
            row['service'] = case.attrib['invocableName']
            row['expected'] = {}
            for node in outputs:
                value = tck_value(node.find('{*}expected'))
                # The selected direct calls return text or a null error result.
                if value is not None and not isinstance(value, str):
                    raise ValueError(f'Unexpected TCK service output in {row["name"]}')
                row['expected'][node.attrib['name']] = {'type': 'null' if value is None else 'string', 'value': value}
                if node.get('errorResult') == 'true':
                    row['tck_error'] = True
        else:
            output, = outputs
            row['decision'] = decisions[output.attrib['name']]
            row['expected'] = tck_value(output.find('{*}expected'))
        rows.append(row)
    return {'root': root, 'files': files, 'cases': rows}


def models(tck):
    level = tck / 'compliance-level-3'
    groups = (
        tck_group(level / '0085-decision-services', ('001', '002', '002_a', '002_b', '002_c', '003', '015')),
        tck_group(level / '0086-import', ('test_001', 'test_002'), ('Imported_Model.dmn',)),
        pricing('v1'), pricing('v2'),
    )
    for group in groups:
        root = ET.fromstring(group['files'][group['root']])
        yield dict(group, namespace=root.attrib['namespace'], model=root.attrib['name'])


def check_engine(groups):
    from SpiffWorkflow.dmn.parser.BpmnDmnParser import BpmnDmnParser

    for group in groups:
        parser = BpmnDmnParser()
        catalog = {ET.fromstring(xml).get('namespace'): {
            'file': filename, 'version': 'reference', 'approvedSha256': sha256(xml.encode()).hexdigest()
        } for filename, xml in group['files'].items()}
        for filename, xml in group['files'].items():
            parser.add_dmn_str(xml, filename, import_namespaces=catalog)
        for row in group['cases']:
            if 'service' in row:
                service = parser.bind_dmn_service(row['service'], ('result',), catalog=catalog)
                try:
                    value = service.invoke(row['input'])
                except ValueError:
                    if row.get('tck_error'):
                        continue
                    raise
            else:
                value = parser.bind_dmn(row['decision'], ('result',), catalog=catalog).evaluate(row['input']).value
            if row.get('tck_error') or value != row['expected']:
                raise AssertionError(f"{row['name']}: got {value!r}")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tck', type=Path, help='TestCases directory in the pinned DMN TCK checkout')
    parser.add_argument('--check', action='store_true', help='check the same rows against SpiffWorkflow')
    args = parser.parse_args()
    if args.check:
        check_engine(models(args.tck))
    else:
        print(json.dumps(list(models(args.tck))))
