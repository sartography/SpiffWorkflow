# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

import unittest

from lxml import etree

from .NamedServiceTest import load
from .reference import tck_results
from .reference.service_cases import pricing


class TckResultsTest(unittest.TestCase):

    def test_expected_error_in_decision_service_outputs(self):
        files = pricing('v1')['files']
        # An undefined fee rate yields null for Fee and Total. Due still returns a date.
        files['fees.dmn'] = files['fees.dmn'].replace('0.04', '1 / 0')
        parser, catalog = load(files)
        model = parser.get_dmn_model('total')

        units = '<inputNode name="Units"><value xsi:type="xs:integer">3</value></inputNode>'
        fee_error = '<resultNode name="Fee" errorResult="1"/>'
        fee_null = '<resultNode name="Fee"><expected><value xsi:nil="true"/></expected></resultNode>'
        total_error = '<resultNode name="Total" errorResult="true"/>'
        due_error = '<resultNode name="Due" errorResult="true"/>'
        due = ('<resultNode name="Due"><expected><value xsi:type="xs:date">2026-12-14</value>'
               '</expected></resultNode>')
        cases = (
            ('single null', 'Fee service', units, fee_error, 'passed'),
            ('null and a date', 'Quote service', units, total_error + due, 'passed'),
            ('non-null error result', 'Quote service', units, total_error + due_error, 'failed'),
            ('wrong sibling type', 'Quote service', units, total_error + due.replace('xs:date', 'xs:string'), 'failed'),
            ('missing named output', 'Quote service', units, total_error.replace('Total', 'Missing') + due, 'failed'),
            ('extra returned output', 'Quote service', units, total_error, 'failed'),
            ('duplicate expectation', 'Fee service', units, fee_error + fee_error, 'failed'),
            ('invocation error with all errors expected', 'Quote service', '', total_error + due_error, 'passed'),
            ('invocation error with a date expected', 'Quote service', '', total_error + due, 'failed'),
            ('invocation error with explicit null expected', 'Fee service', '', fee_null, 'failed'),
        )
        for label, service, inputs, outputs, expected_status in cases:
            with self.subTest(label=label):
                case = etree.fromstring(f'''<testCase xmlns="http://www.omg.org/spec/DMN/20160719/testcase"
                    xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
                    type="decisionService" invocableName="{service}">
                    {inputs}{outputs}</testCase>''')
                status, detail = tck_results._native(parser, model, catalog, case)
                self.assertEqual(status, expected_status, detail)
