# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Run the DMN-015 product contract against a core, Ed browser or Ed CLI test driver."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from .service_cases import pricing


def equal(actual, expected, checkpoint):
    if actual != expected:
        raise AssertionError(f'{checkpoint}: expected {expected!r}, got {actual!r}')


def graph_digest(response, checkpoint):
    digest = response['graphDigest']
    if not isinstance(digest, str) or not digest.strip():
        raise AssertionError(f'{checkpoint}: missing graph digest')
    return digest


def check_call(response, row):
    equal(response['invokedServices'], [row['id']], f'{row["name"]} service evaluations')
    equal(response['networkRequests'], [], f'{row["name"]} external model requests')
    equal(response['outputs'], row['expected'], f'{row["name"]} public outputs')
    return graph_digest(response, row['name'])


def install(project, group, version):
    catalog = {}
    for filename, xml in group['files'].items():
        source = xml.encode('utf-8')
        (project / filename).write_bytes(source)
        namespace = ET.fromstring(xml).attrib['namespace']
        catalog[namespace] = {'file': filename, 'version': version if filename == 'prices.dmn' else 'v1',
                              'approvedSha256': hashlib.sha256(source).hexdigest()}
    return {'project': str(project), 'root': group['root'], 'catalog': catalog}


def verify_saved_models(saved, original):
    # Inspect the full XML from the serialized workflow. The root contains both
    # import links, and the two target namespaces contain different Rate decisions.
    def by_namespace(documents):
        return sorted((ET.fromstring(xml).attrib['namespace'], ET.canonicalize(xml)) for xml in documents)

    equal(by_namespace(saved['modelXml']), by_namespace(original['files'].values()), 'saved import graph')


def check_replay(call):
    """Each call must use a fresh runtime. Only the opaque snapshot crosses into resume."""
    original, edited = pricing('v1'), pricing('v2')
    saved_runs = {}
    with TemporaryDirectory(prefix='dmn39-catalog-') as directory:
        project = Path(directory)
        first = install(project, original, 'v1')
        for row in original['cases']:
            service = row['service']
            request = dict(first, service=service, input=row['input'])
            result = call(dict(request, op='run'))
            digest = check_call(result, row)
            saved = call(dict(request, op='pause'))
            equal(saved['invokedServices'], [], f'{service} ran before the pause')
            equal(graph_digest(saved, service), digest, f'{service} digest at pause')
            if saved['snapshot'] is None:
                raise AssertionError(f'{service}: no saved workflow')
            if service == 'Quote service':
                verify_saved_models(saved, original)
            saved_runs[service] = saved

        second = install(project, edited, 'v2')
        price = 'urn:example:prices'
        stale = dict(second['catalog'])
        stale[price] = dict(stale[price], approvedSha256=first['catalog'][price]['approvedSha256'])
        quote = edited['cases'][0]
        rejected = call(dict(second, op='run', service=quote['service'], input=quote['input'], catalog=stale))
        equal(rejected.get('rejectedImport'), price, 'stale price approval')
        equal(rejected['outputs'], {}, 'stale approval wrote a result')

        for row in edited['cases']:
            service = row['service']
            result = call(dict(second, op='run', service=service, input=row['input']))
            digest = check_call(result, row)
            if service == 'Quote service' and digest == saved_runs[service]['graphDigest']:
                raise AssertionError('Editing the imported price did not change the quote graph digest')

    # The live model files and catalog are gone before either old workflow resumes.
    for row in original['cases']:
        service = row['service']
        saved = saved_runs[service]
        restored = call({'op': 'resume', 'snapshot': saved['snapshot']})
        equal(restored['catalogReads'], [], f'{service} catalog reads during restore')
        equal(check_call(restored, row), saved['graphDigest'], f'{service} restored digest')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stdio', action='store_true', help='exchange newline-delimited JSON with an installed host')
    parser.add_argument('driver', nargs='*', help='test driver command and arguments (use absolute script paths)')
    args = parser.parse_args()

    if args.stdio:
        def exchange(request):
            print(json.dumps(request), flush=True)
            return json.loads(input())
        check_replay(exchange)
        sys.exit(0)
    if not args.driver:
        parser.error('supply a driver command or --stdio')

    def invoke(request):
        with TemporaryDirectory(prefix='dmn39-runtime-') as directory:
            result = subprocess.run(args.driver, cwd=directory, input=json.dumps(request),
                                    stdout=subprocess.PIPE, text=True, check=True, timeout=120)
        return json.loads(result.stdout)

    check_replay(invoke)
    print('Both services passed their fresh and offline replay checks.')
