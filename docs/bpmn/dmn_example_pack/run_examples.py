# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Run the examples from the SpiffWorkflow DMN developer guide."""

import argparse
from collections import Counter
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path
from xml.sax.saxutils import escape

from lxml import etree

from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn import BpmnWorkflow
from SpiffWorkflow.bpmn.exceptions import WorkflowTaskException
from SpiffWorkflow.bpmn.serializer import BpmnWorkflowSerializer
from SpiffWorkflow.dmn.parser import BpmnDmnParser
from SpiffWorkflow.spiff.parser import SpiffBpmnParser
from SpiffWorkflow.spiff.serializer import DEFAULT_CONFIG

from reference.pilot_cases import MATRIX, OVERLAP, matrix, pilots

DATA = Path(__file__).resolve().parent / 'data'
PROCESS = 'Process_bd2e724'
TASK = 'Activity_0diq2z1'


def serializer():
    return BpmnWorkflowSerializer(BpmnWorkflowSerializer.configure(DEFAULT_CONFIG))


def load_workflow(decision, model_xml, inputs, standards=True):
    parser = SpiffBpmnParser()
    parser.add_dmn_str(model_xml)
    if standards:
        parser.bind_dmn(decision, ('result',))
    return build_workflow(parser, decision, inputs)


def build_workflow(parser, decision, inputs):
    bpmn = (DATA / 'business_rule_task.bpmn').read_bytes()
    parser.add_bpmn_str(bpmn.replace(b'>decision_1<', f'>{escape(decision)}<'.encode()))
    workflow = BpmnWorkflow(parser.get_spec(PROCESS))
    workflow.get_next_task(state=TaskState.READY).set_data(result='previous', **inputs)
    return workflow


def complete(workflow, output='result'):
    workflow.do_engine_steps()
    if not workflow.is_completed():
        raise RuntimeError('The example workflow did not complete')
    return workflow.data[output]


def model_revisions(model):
    cell = f'id="{model["cell"]}"><text>'
    original = cell + escape(model['before']) + '</text>'
    edited = cell + escape(model['after']) + '</text>'
    if model['xml'].count(original) != 1:
        raise ValueError(f'Expected one occurrence of {original!r}')
    return {'before': model['xml'].encode(), 'after': model['xml'].replace(original, edited).encode()}


def check(label, actual, expected):
    if actual != expected:
        raise AssertionError(f'{label}: expected {expected!r}, got {actual!r}')
    print(f'{label}: {json.dumps(actual, sort_keys=True)}')


def _check_case(label, decision, xml, inputs, expected, unordered=False):
    workflow = load_workflow(decision, xml, inputs)
    if isinstance(expected, dict) and 'error' in expected:
        try:
            complete(workflow)
        except WorkflowTaskException as error:
            if expected['error'] not in str(error):
                raise
            task, = workflow.get_tasks(spec_name=TASK, state=TaskState.ERROR)
            check(label, task.data['result'], 'previous')
            print(f'  Expected error: {expected["error"]}')
        else:
            raise AssertionError(f'{label}: expected {expected["error"]}')
        return

    result = complete(workflow)
    if unordered and isinstance(expected, list):
        if Counter(result) != Counter(expected):
            raise AssertionError(f'{label}: expected matching counts for {expected!r}, got {result!r}')
        print(f'{label}: {json.dumps(result)} (order unspecified)')
    else:
        check(label, result, expected)


def run_cases(models):
    for model in models:
        name = model.get('name', model['decision'])
        for revision, xml in model_revisions(model).items():
            for case in model['cases']:
                label = f'{name} / {case["name"]} / {revision}'
                _check_case(label, model['decision'], xml, case['input'], case[revision],
                            unordered=model.get('unordered', False))


def expressions():
    parser = BpmnDmnParser()
    parser.add_dmn_file(DATA / 'reusable_fee.dmn')
    quote = parser.bind_dmn('quote', ('result',))
    check('Quote', quote.evaluate({'Amounts': [4, -2, 0, 4, 3]}).value, {'one': 8, 'many': [12, 0, 12, 9]})
    check('Quote for an empty list', quote.evaluate({'Amounts': []}).value, {'one': 8, 'many': []})

    parser.add_dmn_file(DATA / 'bounded_feel/pricing.dmn')
    price = parser.bind_dmn('pricing', ('result',))
    for day, expected in [('2026-12-28', [0.27]), ('2027-01-05', [0.3])]:
        inputs = {'orderDate': day, 'unitPrice': 0.1, 'quantity': 3}
        check(f'Price for {day}', price.evaluate(inputs).value, expected)

    for language, expected in [('FEEL', None), ('B-FEEL', False)]:
        parser = BpmnDmnParser()
        xml = (DATA / 'null_check.dmn').read_bytes().replace(b'/B-FEEL/', f'/{language}/'.encode())
        parser.add_dmn_str(xml)
        check(language, parser.bind_dmn('check', ('result',)).evaluate({}).value, expected)


def service():
    directory = DATA / 'named_services'
    catalog = json.loads((directory / 'catalog.json').read_text(encoding='utf-8'))
    parser = SpiffBpmnParser()
    for record in catalog.values():
        filename = record['file']
        content = (directory / filename).read_bytes()
        if record['approvedSha256'] != sha256(content).hexdigest():
            raise ValueError(f'{filename} does not match the example catalog')
        parser.add_dmn_str(content, filename, import_namespaces=catalog)
    quote = parser.bind_dmn_service('Quote service', ('result',), catalog=catalog)
    inputs = {'Units': 3}
    expected = {
        'Total': {'type': 'number', 'value': '0.31'},
        'Due': {'type': 'date', 'value': '2026-12-14'},
    }
    check('Quote service', quote.invoke(inputs), expected)
    ref = 'urn:example:pricing#quoteService'
    check('Quote service from BPMN', complete(build_workflow(parser, ref, inputs)), expected)
    try:
        quote.invoke({'Units': '3'})
    except ValueError:
        print('Quote service rejected Units as text')
    else:
        raise AssertionError('Quote service accepted text for its numeric input')


def pause_at_decision(workflow):
    task = workflow.get_next_task(state=TaskState.READY)
    while task.task_spec.name != TASK:
        task.run()
        task = workflow.get_next_task(state=TaskState.READY)
    return workflow


def snapshots():
    invoice = next(row for row in pilots() if row['decision'] == 'invoice')
    revisions = model_revisions(invoice)
    inputs = {'amount': 750, 'bankChanged': False}
    original = pause_at_decision(load_workflow('invoice', revisions['before'], inputs))
    saved = serializer().serialize_json(original)
    spec = json.loads(saved)['spec']
    rule = spec['task_specs'][TASK]
    check('Saved profile', rule['dmn_execution_profile'], 'standards')
    if spec['dmn_models'][rule['dmn_model_ref']]['xml'].encode() != revisions['before']:
        raise AssertionError('Snapshot did not contain the original DMN XML')

    # The new run loads the edited source. Restore takes only the saved JSON.
    check('Fresh workflow after the edit', complete(load_workflow('invoice', revisions['after'], inputs)), 'approve')
    check('Restored workflow from before the edit', complete(serializer().deserialize_json(saved)), 'review')

    # Place the historical table in a paused workflow envelope for this example.
    # Existing snapshots already contain the table and go straight to deserialize_json.
    xml = (DATA / 'business_rules.dmn').read_bytes()
    legacy = pause_at_decision(load_workflow('decision_1', xml, {}, standards=False))
    check('Trusted legacy Python workflow', complete(legacy, 'answer'), 'Y')
    paused = pause_at_decision(load_workflow('decision_1', xml, {}, standards=False))
    wire = json.loads(serializer().serialize_json(paused))
    spec = wire['spec']
    spec.pop('dmn_models')
    task = spec['task_specs'][TASK]
    for key in ('dmn_model_ref', 'dmn_namespace', 'dmn_decision_id', 'dmn_execution_profile', 'dmn_output_path'):
        del task[key]
    task['decision_table'] = json.loads((DATA / 'legacy_spiff_table.json').read_text(encoding='utf-8'))
    restored = serializer().deserialize_json(json.dumps(wire))
    check('Restored unversioned table', complete(restored, 'answer'), 'Y')


def invoice_pilots():
    run_cases(pilots())

    queue = etree.parse(DATA / 'policy_pilots/queue.dmn')
    table = queue.find('.//{*}decisionTable')
    purchase_order, quality = table.findall('{*}rule')
    inputs = {'amount': 12500, 'missingPO': True, 'lowConfidence': True}
    _check_case('FIRST / purchase order row first', 'queue', etree.tostring(queue),
                inputs, 'AP approval')

    purchase_order.addprevious(quality)
    _check_case('FIRST / low confidence row first', 'queue', etree.tostring(queue),
                inputs, 'Data quality')

    table.set('hitPolicy', 'UNIQUE')
    _check_case('UNIQUE / same overlapping queue rows', 'queue', etree.tostring(queue),
                inputs, OVERLAP)


def hit_policies():
    run_cases(matrix(MATRIX))

    fees = etree.parse(DATA / 'policy_pilots/fees.dmn')
    table = fees.find('.//{*}decisionTable')
    inputs = {'units': 3}
    table.set('hitPolicy', 'OUTPUT ORDER')
    _check_case('OUTPUT ORDER / 20 before 10', 'fees', etree.tostring(fees),
                inputs, [20, 20, 10])

    table.find('{*}output/{*}outputValues/{*}text').text = '30, 10, 20'
    _check_case('OUTPUT ORDER / 10 before 20', 'fees', etree.tostring(fees),
                inputs, [10, 20, 20])

    table.set('hitPolicy', 'RULE ORDER')
    _check_case('RULE ORDER / same fee rows', 'fees', etree.tostring(fees),
                inputs, [20, 10, 20])


EXAMPLES = {
    'pilots': invoice_pilots,
    'policies': hit_policies,
    'expressions': expressions,
    'service': service,
    'snapshots': snapshots,
}


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('example', nargs='?', choices=['all', *EXAMPLES], default='all')
    selected = args.parse_args().example
    print(f'SpiffWorkflow {version("SpiffWorkflow")}')
    if selected == 'all':
        for example in EXAMPLES.values():
            example()
    else:
        EXAMPLES[selected]()


if __name__ == '__main__':
    main()
