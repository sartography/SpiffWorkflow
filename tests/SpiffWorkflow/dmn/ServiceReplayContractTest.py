# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Controls for the test driver and fixtures. Product drivers supply their own observations."""

from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import Mock

from lxml import etree

from SpiffWorkflow.dmn.parser.xml import SCHEMAS, validate_dmn_tree
from .reference.service_cases import DATA, pricing
from .reference.service_replay import check_replay


def observations():
    original, edited = pricing('v1'), pricing('v2')
    quote, fee = (row['expected'] for row in original['cases'])
    new_quote, new_fee = (row['expected'] for row in edited['cases'])
    quote_id, fee_id = (row['id'] for row in original['cases'])

    def completed(outputs, service_id, digest):
        return {'outputs': deepcopy(outputs), 'graphDigest': digest, 'invokedServices': [service_id], 'networkRequests': []}

    return {
        'original quote': completed(quote, quote_id, 'quote-v1'),
        'pause quote': {'snapshot': 'saved quote', 'graphDigest': 'quote-v1', 'invokedServices': [],
                        'modelXml': list(original['files'].values())},
        'original fee': completed(fee, fee_id, 'fee-v1'),
        'pause fee': {'snapshot': 'saved fee', 'graphDigest': 'fee-v1', 'invokedServices': []},
        'stale approval': {'rejectedImport': 'urn:example:prices', 'outputs': {}},
        'edited quote': completed(new_quote, quote_id, 'quote-v2'),
        'edited fee': completed(new_fee, fee_id, 'fee-v2'),
        'resume quote': dict(completed(quote, quote_id, 'quote-v1'), catalogReads=[]),
        'resume fee': dict(completed(fee, fee_id, 'fee-v1'), catalogReads=[]),
    }


class ServiceReplayContractTest(unittest.TestCase):
    def test_fixture_models_match_their_declared_schemas(self):
        for path in DATA.rglob('*.dmn'):
            with self.subTest(source=path):
                validate_dmn_tree(etree.parse(str(path)).getroot(), SCHEMAS, str(path))

    def test_catalog_edit_and_offline_driver_inputs(self):
        records = iter(observations().values())
        requests = []
        for_restore = ['saved quote', 'saved fee']

        def observe(request):
            if request['op'] == 'resume':
                self.assertFalse(Path(requests[0]['project']).exists())
                self.assertEqual(request, {'op': 'resume', 'snapshot': for_restore.pop(0)})
            requests.append(request)
            return next(records)

        check_replay(observe)
        self.assertEqual(len(requests), 9)
        first, stale, edited = (requests[i]['catalog'] for i in (0, 4, 5))
        self.assertEqual(requests[0]['project'], requests[5]['project'])
        self.assertEqual(first['urn:example:fees'], edited['urn:example:fees'])
        self.assertEqual(first['urn:example:pricing'], edited['urn:example:pricing'])
        prices = 'urn:example:prices'
        self.assertEqual(stale[prices]['version'], edited[prices]['version'])
        self.assertEqual(stale[prices]['approvedSha256'], first[prices]['approvedSha256'])
        self.assertNotEqual(first[prices]['approvedSha256'], edited[prices]['approvedSha256'])

    def test_replay_contract_rejects_bad_observations(self):
        wrong_link = [xml.replace('urn:example:prices#rate', 'urn:example:fees#rate')
                      for xml in pricing('v1')['files'].values()]
        for step, key, wrong in (
                ('original quote', 'outputs', dict(observations()['original quote']['outputs'], Net='private')),
                ('original fee', 'outputs', {'Fee': {'type': 'number', 'value': '0.27'}}),
                ('pause quote', 'modelXml', [pricing('v1')['files']['services.dmn']]),
                ('pause quote', 'modelXml', list(pricing('v2')['files'].values())),
                ('pause quote', 'modelXml', wrong_link),
                ('pause quote', 'invokedServices', ['urn:example:pricing#quoteService']),
                ('stale approval', 'rejectedImport', None),
                ('edited quote', 'graphDigest', 'quote-v1'),
                ('resume quote', 'outputs', observations()['edited quote']['outputs']),
                ('resume quote', 'outputs', {'Total': {'type': 'number', 'value': '0.31'},
                                             'Due': {'type': 'string', 'value': '2026-12-14'}}),
                ('resume quote', 'graphDigest', 'quote-v2'),
                ('resume quote', 'invokedServices', []),
                ('resume quote', 'catalogReads', ['prices.dmn']),
                ('resume quote', 'networkRequests', ['catalog']),
                ('resume fee', 'outputs', {})):
            with self.subTest(step=step, key=key, wrong=wrong):
                records = observations()
                records[step][key] = wrong
                with self.assertRaises(AssertionError):
                    check_replay(Mock(side_effect=records.values()))
