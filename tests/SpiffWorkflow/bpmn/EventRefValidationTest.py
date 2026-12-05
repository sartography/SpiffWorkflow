import unittest

from SpiffWorkflow.bpmn.parser.BpmnParser import BpmnParser
from SpiffWorkflow.bpmn.parser.ValidationException import ValidationException
from SpiffWorkflow.spiff.parser.process import SpiffBpmnParser

PROCESS = '''<?xml version="1.0" encoding="UTF-8"?>
<bpmn:definitions xmlns:bpmn="http://www.omg.org/spec/BPMN/20100524/MODEL" id="defs" targetNamespace="test">
  <bpmn:process id="process" isExecutable="true">
    <bpmn:startEvent id="start"><bpmn:outgoing>flow_1</bpmn:outgoing>{start_definition}</bpmn:startEvent>
    <bpmn:sequenceFlow id="flow_1" sourceRef="start" targetRef="event" />
    <bpmn:{event_tag} id="event"><bpmn:incoming>flow_1</bpmn:incoming>{outgoing}{definition}</bpmn:{event_tag}>
    {tail}
  </bpmn:process>
  {declarations}
</bpmn:definitions>'''

TAIL = '''<bpmn:sequenceFlow id="flow_2" sourceRef="event" targetRef="end" />
    <bpmn:endEvent id="end"><bpmn:incoming>flow_2</bpmn:incoming></bpmn:endEvent>'''


def bpmn(definition, declarations, event_tag='intermediateCatchEvent', start_definition=''):
    is_end = event_tag == 'endEvent'
    return PROCESS.format(
        event_tag=event_tag,
        definition=definition,
        declarations=declarations,
        start_definition=start_definition,
        outgoing='' if is_end else '<bpmn:outgoing>flow_2</bpmn:outgoing>',
        tail='' if is_end else TAIL,
    )


# Each kind on an event that parses it, with a reference to an element that is not declared.
DANGLING = {
    'signal': ('intermediateCatchEvent', '<bpmn:signalEventDefinition signalRef="missing" />', 'Expected a Signal node'),
    'message': ('intermediateCatchEvent', '<bpmn:messageEventDefinition messageRef="missing" />', 'Expected a Message node'),
    'error': ('endEvent', '<bpmn:errorEventDefinition errorRef="missing" />', 'Expected an Error node'),
    'escalation': ('endEvent', '<bpmn:escalationEventDefinition escalationRef="missing" />', 'Expected an Escalation node'),
}


class EventRefValidationTest(unittest.TestCase):

    def parse(self, parser_class, xml):
        parser = parser_class()
        parser.add_bpmn_str(xml.encode(), 'test.bpmn')
        return parser, parser.get_spec('process')

    def test_dangling_references_raise_validation_errors(self):
        for parser_class in (BpmnParser, SpiffBpmnParser):
            for kind, (event_tag, definition, expected) in DANGLING.items():
                with self.subTest(parser=parser_class.__name__, kind=kind):
                    with self.assertRaises(ValidationException) as context:
                        self.parse(parser_class, bpmn(definition, '', event_tag))
                    message = str(context.exception)
                    self.assertIn(f"{expected} with id 'missing'", message)
                    self.assertNotIn('TypeError', message)
                    # The error points at the task, so applications can highlight it.
                    self.assertEqual(context.exception.id, 'event')

    def test_unnamed_signal_and_message_declarations_parse(self):
        cases = {
            'signal': ('<bpmn:signalEventDefinition signalRef="ref" />', '<bpmn:signal id="ref" />'),
            'message': ('<bpmn:messageEventDefinition messageRef="ref" />', '<bpmn:message id="ref" />'),
        }
        for parser_class in (BpmnParser, SpiffBpmnParser):
            for kind, (definition, declaration) in cases.items():
                with self.subTest(parser=parser_class.__name__, kind=kind):
                    _, spec = self.parse(parser_class, bpmn(definition, declaration))
                    self.assertIsNone(spec.task_specs['event'].event_definition.name)

    def test_start_messages_with_bad_reference_raises_validation_error(self):
        cases = {
            'dangling': ('messageRef="missing"', "Expected a Message node with id 'missing'"),
            'absent': ('', 'Could not find messageRef'),
        }
        for parser_class in (BpmnParser, SpiffBpmnParser):
            for case, (ref, expected) in cases.items():
                with self.subTest(parser=parser_class.__name__, case=case):
                    xml = bpmn('', '', start_definition=f'<bpmn:messageEventDefinition {ref} />')
                    parser = parser_class()
                    parser.add_bpmn_str(xml.encode(), 'test.bpmn')
                    with self.assertRaises(ValidationException) as context:
                        parser.get_process_parser('process').start_messages()
                    self.assertIn(expected, str(context.exception))
                    # The error points at the start event, so applications can highlight it.
                    self.assertEqual(context.exception.id, 'start')
                    self.assertEqual(context.exception.file_name, 'test.bpmn')
