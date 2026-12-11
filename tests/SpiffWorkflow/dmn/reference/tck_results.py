# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Measure published SpiffWorkflow or prepare original TCK cases for an Ed browser worker."""

import argparse
from collections import Counter
from copy import deepcopy
from datetime import date, datetime, time
from decimal import Decimal
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
import subprocess

from lxml import etree
from SpiffWorkflow.bpmn.parser.ValidationException import ValidationException
from SpiffWorkflow.dmn.engine.feel_values import duration
from SpiffWorkflow.dmn.parser.BpmnDmnParser import BpmnDmnParser

PIN = 'ce9dbb4fd378cd5e07f38282dd32ad253b22d940'
XSI = '{http://www.w3.org/2001/XMLSchema-instance}'
XS = 'http://www.w3.org/2001/XMLSchema'
TCK = '{http://www.omg.org/spec/DMN/20160719/testcase}'
PRODUCT_ERRORS = (ValidationException, ValueError, ArithmeticError, etree.LxmlError)


def _status(state, detail=''):
    return [state, ' '.join(str(detail).split())]


def _rejection(error):
    message = ' '.join(str(error).split())
    explicit = ('unsupported', 'not supported', 'outside the supported', 'not implemented', 'must not request an external resource')
    return _status('unsupported' if any(s in message.lower() for s in explicit) else 'failed', message)


def _named_values(nodes):
    result = {}
    for node in nodes:
        name = node.get('name')
        if not name or name in result:
            raise ValueError('Harness cannot represent an unnamed or repeated context key')
        result[name] = _value(node)
    return result


def _value(node):
    """Read XML Schema values without converting through a binary float."""
    if node is None:
        raise ValueError('TCK result has no expected value')
    if node.get(XSI + 'nil') in ('true', '1'):
        return None
    if node.find(TCK + 'extensionElements') is not None:
        raise ValueError('TCK value uses extensions')
    scalar = node.find(TCK + 'value')
    if scalar is None:
        items = node.find(TCK + 'list')
        if items is None:
            return _named_values(node.findall(TCK + 'component'))
        return None if items.get(XSI + 'nil') in ('1', 'true') else [_value(v) for v in items.findall(TCK + 'item')]
    if scalar.get(XSI + 'nil') in ('true', '1'):
        return None
    name = scalar.get(XSI + 'type')
    text = scalar.text or ''
    if name is None:
        return text
    prefix, _, kind = name.rpartition(':')
    if scalar.nsmap.get(prefix or None) != XS:
        raise ValueError(f'Unknown TCK value type {name}')
    if kind == 'string':
        return text
    text = text.strip()
    if kind == 'boolean':
        return {'true': True, 'false': False, '1': True, '0': False}[text]
    if kind in ('decimal', 'double', 'float', 'integer'):
        return Decimal(text)
    if kind == 'duration':
        parsed = duration(text)
        if parsed is None:
            raise ValueError(f'Cannot decode duration {text}')
        return parsed
    if kind in ('date', 'dateTime', 'time'):
        return {'date': date, 'dateTime': datetime, 'time': time}[kind].fromisoformat(text.replace('Z', '+00:00'))
    raise ValueError(f'Unknown TCK value type {kind}')


def _wire(node):
    """Restore the scalar types of actual results before comparing with the XML expectation."""
    kind, value = node['type'], node['value']
    if kind == 'number':
        return Decimal(value)
    if kind == 'list':
        return [_wire(v) for v in value]
    if kind == 'context':
        return {k: _wire(v) for k, v in value.items()}
    if kind in ('date', 'time', 'date and time'):
        return {'date': date, 'time': time, 'date and time': datetime}[kind].fromisoformat(value.replace('Z', '+00:00'))
    if kind in ('years and months duration', 'days and time duration'):
        return duration(value)
    if kind in ('null', 'string', 'boolean'):
        return value
    raise ValueError(f'Unrecognized typed result {kind}')


def _key(v):
    if type(v) is list:
        return (list, tuple(map(_key, v)))
    if type(v) is dict:
        return (dict, tuple(sorted((k, _key(item)) for k, item in v.items())))
    return (type(v), v)


def _files(directory, root_name):
    sources = {f.name: f.read_bytes().decode('utf-8') for f in directory.glob('*.dmn')}
    definitions = {n: etree.fromstring(x.encode()) for n, x in sources.items()}
    names = [root_name]
    for name in names:
        for imp in definitions[name].findall('{*}import'):
            ns = imp.get('namespace')
            matches = [n for n, doc in definitions.items() if doc.get('namespace') == ns]
            loc = imp.get('locationURI')
            if loc in matches:
                matches = [loc]
            if len(matches) == 1 and matches[0] not in names:
                names.append(matches[0])
    files = {n: sources[n] for n in names}
    catalog = {definitions[n].get('namespace'): {'file': n, 'version': PIN,
               'approvedSha256': sha256(files[n].encode()).hexdigest()} for n in names}
    return definitions[root_name], files, catalog


def _source(tck, family):
    head = subprocess.check_output(['git', '-C', str(tck), 'rev-parse', 'HEAD'], text=True).strip()
    if head != PIN or subprocess.check_output(['git', '-C', str(tck), 'status', '--porcelain', '--', 'TestCases', 'docs']):
        raise ValueError(f'Use a clean checkout of the pinned corpus {PIN}')
    for path in sorted((tck / 'TestCases').glob('compliance-level-*/*/*-test-*.xml')):
        if family and path.parent.name != family:
            continue
        xml = etree.parse(str(path)).getroot()
        name = xml.findtext(TCK + 'modelName')
        doc, files, catalog = _files(path.parent, name)
        yield path.relative_to(tck).as_posix(), xml, name, doc, files, catalog


def _one_case(root, case):
    # Preserve namespace prefixes bound in xsi:type attribute values.
    copy = etree.Element(root.tag, dict(root.attrib), nsmap=root.nsmap)
    for child in root:
        if child.tag != TCK + 'testCase' or child is case:
            copy.append(deepcopy(child))
    return etree.tostring(copy, encoding='unicode')


def _native(parser, model, catalog, case):
    outputs = case.findall(TCK + 'resultNode')
    if not outputs:
        return _status('unrun', 'No result oracle')
    kind = case.get('type', 'decision')
    if kind == 'bkm':
        return _status('unsupported', 'No public direct BKM invocation')
    namespace = model.namespace
    if any(n.get('namespace') not in (None, '', namespace) for n in [case, *case.findall(TCK + 'inputNode'), *outputs]):
        return _status('unrun', 'Harness does not bind namespace-qualified case fields')
    try:
        inputs = _named_values(case.findall(TCK + 'inputNode'))
        expected = {n.get('name'): _value(n.find(TCK + 'expected')) for n in outputs if n.get('errorResult') not in ('true','1')}
    except (KeyError, ValueError, ArithmeticError) as e:
        return _status('unrun', e)
    if kind == 'decisionService':
        try:
            service = parser.bind_dmn_service(case.get('invocableName'), ('result',), catalog=catalog)
        except PRODUCT_ERRORS as e:
            return _rejection(e)
        try:
            actual = {k: _wire(v) for k, v in service.invoke(inputs).items()}
        except PRODUCT_ERRORS as e:
            rejection = _rejection(e)
            return _status('passed') if not expected and rejection[0] == 'failed' else rejection
        # A successful call must return every named output, including null for an expected error.
        for node in outputs:
            expected.setdefault(node.get('name'), None)
        if len(expected) == len(outputs) and _key(expected) == _key(actual):
            return _status('passed')
        return _status('failed', f'Expected service outputs {expected!r}, received {actual!r}')
    decisions = {n.get('name', key): key for key, n in model.decisions.items()}
    outcomes = []
    for node in outputs:
        name = node.get('name')
        if name not in decisions:
            outcomes.append(_status('unrun', f'Cannot resolve expected decision {name!r}'))
            continue
        try:
            engine = parser.bind_dmn(f'{model.filename}#{decisions[name]}', ('result',), result_format='typed', catalog=catalog)
        except PRODUCT_ERRORS as e:
            outcomes.append(_rejection(e))
            continue
        try:
            result = engine.evaluate(inputs)
        except PRODUCT_ERRORS as e:
            rejection = _rejection(e)
            outcomes.append(_status('passed') if name not in expected and rejection[0] == 'failed' else rejection)
            continue
        actual = _wire(result.value)
        # As in the TCK's Drools runner, an expected-error case also passes when its value is null.
        ok = (name in expected and _key(expected[name]) == _key(actual)) or (name not in expected and actual is None)
        table = getattr(engine, 'decision_table', None)
        if name in expected and table and table.hit_policy == 'COLLECT' and not table.aggregation and type(actual) is list and type(expected[name]) is list:
            ok = Counter(map(_key, actual)) == Counter(map(_key, expected[name]))
        outcomes.append(_status('passed') if ok else _status('failed', f'{name}: expected {expected.get(name, "an evaluation error")!r}, received {actual!r}'))
    return _worst(outcomes)


def _worst(outcomes):
    order = ['failed', 'unsupported', 'unrun', 'passed']
    return min(outcomes, key=lambda pair: order.index(pair[0]))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('tck', type=Path)
    cli.add_argument('output', type=Path)
    cli.add_argument('--ed-inputs', action='store_true')
    cli.add_argument('--family', help='Run only the named TCK directory')
    args = cli.parse_args()
    total = 0
    with args.output.open('w', encoding='utf-8') as stream:
        for path, xml, name, root, files, catalog in _source(args.tck, args.family):
            cases = xml.findall(TCK + 'testCase')
            if args.ed_inputs:
                inputs = [{'id': c.get('id'), 'tck': _one_case(xml, c)} for c in cases]
                row = {'path': path, 'name': name, 'files': files, 'catalog': catalog, 'cases': inputs,
                       'namespace': root.get('namespace'), 'imports': bool(root.findall('{*}import')),
                       'decisions': [n.get('id') or n.get('name') for n in root.findall('{*}decision')]}
                stream.write(json.dumps(row) + '\n')
            else:
                parser = BpmnDmnParser()
                problem = None
                try:
                    models = {f: parser.add_dmn_str(source, f, import_namespaces=catalog) for f, source in files.items()}
                except PRODUCT_ERRORS as e:
                    problem = _rejection(e)
                for case in cases:
                    score = problem or _native(parser, models[name], catalog, case)
                    stream.write(json.dumps({'path': path, 'id': case.get('id'),
                                             'read': problem or _status('passed'), 'execution': score}) + '\n')
            total += len(cases)
    if not total or (not args.family and total != 3437):
        raise ValueError(f'Unexpected TCK case count {total}')
    print(f'{total} original TCK cases; SpiffWorkflow {version("SpiffWorkflow")}; {PIN}')


if __name__ == '__main__':
    main()
