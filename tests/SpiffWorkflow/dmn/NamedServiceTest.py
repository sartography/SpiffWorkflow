# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import socket
import unittest
from unittest.mock import patch

from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn import BpmnWorkflow
from SpiffWorkflow.bpmn.serializer import BpmnWorkflowSerializer
from SpiffWorkflow.dmn.engine.standards import DecisionService
from SpiffWorkflow.dmn.parser.catalog import DmnImportError, ModelGraph
from SpiffWorkflow.dmn.parser.BpmnDmnParser import BpmnDmnParser

from .StandardsDecisionTest import ADAPTERS, DATA
from .reference.service_cases import pricing
from .reference.service_replay import check_replay


def load(files):
    from lxml import etree
    parser = BpmnDmnParser()
    catalog = {etree.fromstring(xml.encode()).get('namespace'): {
        'file': name, 'version': 'v1', 'approvedSha256': sha256(xml.encode()).hexdigest()
    } for name, xml in files.items()}
    for name, xml in files.items():
        parser.add_dmn_str(xml, name, import_namespaces=catalog)
    return parser, catalog


def workflow_operation(request, adapter):
    parser_type, config, bpmn, process, task_id, old_ref = adapter
    serializer = BpmnWorkflowSerializer(BpmnWorkflowSerializer.configure(config))
    invoked, network = [], []
    evaluate = DecisionService.evaluate

    def observe(service, data):
        definition = service.definition
        invoked.append(f'{definition.model_namespace}#{definition.decision_id}')
        return evaluate(service, data)

    def reject_connection(sock, address):
        network.append(str(address))
        raise AssertionError('Unexpected model connection')

    with patch.object(DecisionService, 'evaluate', observe), patch.object(socket.socket, 'connect', reject_connection), \
            patch.object(ModelGraph, 'from_catalog', wraps=ModelGraph.from_catalog) as reads:
        if request['op'] == 'resume':
            workflow = serializer.deserialize_json(request['snapshot'])
        else:
            parser = parser_type()
            catalog = request['catalog']
            for record in catalog.values():
                name = record['file']
                parser.add_dmn_str((Path(request['project']) / name).read_bytes(), name, import_namespaces=catalog)
            try:
                service = parser.bind_dmn_service(request['service'], ('result',), catalog=catalog)
            except DmnImportError as error:
                return {'rejectedImport': error.namespace, 'outputs': {}}
            ref = service.definition.model_namespace + '#' + service.definition.decision_id
            parser.add_bpmn_str((DATA.parent.parent / bpmn).read_bytes().replace(old_ref.encode(), ref.encode()))
            workflow = BpmnWorkflow(parser.get_spec(process))
            workflow.get_next_task(state=TaskState.READY).set_data(x=3, **request['input'])
            while (task := workflow.get_next_task(state=TaskState.READY)).task_spec.name != task_id:
                task.run()
        engine = workflow.spec.task_specs[task_id].dmnEngine
        result = {'graphDigest': engine.model_graph.digest, 'invokedServices': invoked, 'networkRequests': network}
        if request['op'] == 'pause':
            result['snapshot'] = serializer.serialize_json(workflow)
            records = serializer.to_dict(workflow)['spec']['dmn_models']
            result['modelXml'] = [record['xml'] for record in records.values()]
        else:
            workflow.do_engine_steps()
            result['outputs'] = workflow.data['result']
        result['catalogReads'] = [call.args[0].namespace for call in reads.call_args_list]
        return result


class NamedServiceTest(unittest.TestCase):
    def test_fresh_and_offline_product_contract(self):
        for adapter in ADAPTERS:
            with self.subTest(parser=adapter[0].__name__):
                check_replay(lambda request: workflow_operation(request, adapter))

    def test_direct_calls_by_name_and_qualified_id(self):
        for version in ('v1', 'v2'):
            group = pricing(version)
            parser, catalog = load(group['files'])
            for row in group['cases']:
                for ref in (row['service'], row['id']):
                    self.assertEqual(parser.invoke_dmn_service(ref, row['input'], catalog=catalog), row['expected'])
                for inputs in ({}, {'Units': '3'}, {'Units': True}, {'Units': None}, {'Units': 3, 'Net': 7}):
                    with self.assertRaises(ValueError):
                        parser.invoke_dmn_service(row['service'], inputs, catalog=catalog)
                with self.assertRaisesRegex(ValueError, 'host approval'):
                    parser.get_engine(row['id'], None)

    def test_replacing_an_import_requires_a_new_binding(self):
        parser, catalog = load(pricing('v1')['files'])
        quote = parser.bind_dmn_service('Quote service', ('quote',), catalog=catalog)
        ref = 'urn:example:pricing#quoteService'
        self.assertIs(parser.get_engine(ref, None), quote)
        xml = pricing('v2')['files']['prices.dmn']
        parser.add_dmn_str(xml, 'prices.dmn')
        with self.assertRaisesRegex(ValueError, 'changed after host approval'):
            parser.get_engine(ref, None)
        with self.assertRaises(DmnImportError):
            parser.bind_dmn_service('Quote service', ('quote',), catalog=catalog)
        self.assertEqual(quote.invoke({'Units': 3}), pricing('v1')['cases'][0]['expected'])

    def test_saved_revisions_and_versions_must_match_the_graph(self):
        parser, catalog = load(pricing('v1')['files'])
        graph = parser.bind_dmn_service('Quote service', ('quote',), catalog=catalog).model_graph
        models = {model.source.ref: model for model in graph.models.values()}
        for field in ('version', 'ref'):
            saved = deepcopy(graph.saved())
            saved['models']['urn:example:fees'][field] = 'different'
            with self.assertRaises(ValueError):
                ModelGraph.restore(graph.root, saved, models)
        revised = deepcopy(catalog)
        revised['urn:example:fees']['version'] = 'v2'
        with self.assertRaisesRegex(DmnImportError, 'version'):
            graph.check_approval(revised)
        with self.assertRaisesRegex(DmnImportError, 'missing local catalog'):
            graph.check_approval({})

    def test_input_decision_uses_the_service_argument(self):
        xml = pricing('v1')['files']['services.dmn']
        xml = xml.replace('<inputData href="#units"/>', '<inputDecision href="#net"/>', 1)
        parser, catalog = load(dict(pricing('v1')['files'], **{'services.dmn': xml.replace('<encapsulatedDecision href="#net"/>', '')}))
        result = parser.invoke_dmn_service('Quote service', {'Net': 5}, catalog=catalog)
        self.assertEqual(result['Total'], {'type': 'number', 'value': '5.04'})


    def test_transitive_versions_select_the_approved_file_and_service_contract(self):
        files = pricing('v1')['files'].copy()
        base_ns = 'urn:example:base'
        model_ns = 'https://www.omg.org/spec/DMN/20230324/MODEL/'
        value = files['prices.dmn']
        files['base.dmn'] = value.replace('urn:example:prices', base_ns)
        price = value.replace('<decision ', f'<import name="Base" namespace="{base_ns}" importType="{model_ns}"/><decision ', 1)
        price = price.replace('<literalExpression>', f'<informationRequirement><requiredDecision href="{base_ns}#rate"/></informationRequirement><literalExpression>', 1)
        files['prices.dmn'] = price.replace('<text>0.09</text>', '<text>Base.Rate</text>')
        parser, catalog = load(files)
        service = parser.bind_dmn_service('Quote service', ('quote',), catalog=catalog)
        self.assertEqual(service.required_inputs, {'Units': 'number'})
        self.assertEqual(service.output_types, {'Total': 'number', 'Due': 'date'})
        self.assertIn(base_ns, service.model_graph.records)
        self.assertEqual(service.invoke({'Units': 3}), pricing('v1')['cases'][0]['expected'])
        revision = files['base.dmn'].replace('<text>0.09</text>', '<text>0.14</text>')
        parser.add_dmn_str(revision, 'base-v2.dmn')
        catalog[base_ns] = {'file': 'base-v2.dmn', 'version': 'v2', 'approvedSha256': sha256(revision.encode()).hexdigest()}
        updated = parser.bind_dmn_service('Quote service', ('quote',), catalog=catalog)
        self.assertNotEqual(updated.model_graph.digest, service.model_graph.digest)
        self.assertEqual(updated.invoke({'Units': 3}), pricing('v2')['cases'][0]['expected'])
