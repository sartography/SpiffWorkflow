# Copyright (C) 2023, 2026 Sartography
#
# This file is part of SpiffWorkflow.
#
# SpiffWorkflow is free software; you can redistribute it and/or
# modify it under the terms of the GNU Lesser General Public
# License as published by the Free Software Foundation; either
# version 3.0 of the License, or (at your option) any later version.
#
# SpiffWorkflow is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
# Lesser General Public License for more details.
#
# You should have received a copy of the GNU Lesser General Public
# License along with this library; if not, write to the Free Software
# Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA
# 02110-1301  USA

import ast
from hashlib import sha256

from lxml import etree

from SpiffWorkflow.bpmn.parser.node_parser import NodeParser
from SpiffWorkflow.bpmn.parser.ValidationException import ValidationException
from SpiffWorkflow.dmn.engine.DMNEngine import DMNEngine
from SpiffWorkflow.dmn.engine.standards import BoxedExpression, StandardsDecision
from SpiffWorkflow.dmn.engine import feel
from SpiffWorkflow.dmn.engine.feel_values import TYPES
from .boxed import bind_knowledge_model, compile_box, decision_logic

from SpiffWorkflow.dmn.specs.model import (
    Decision,
    DecisionTable,
    DmnSource,
    InputEntry,
    OutputEntry,
    Input,
    Output,
    Rule,
)


class DMNParser(NodeParser):
    """One model document. Its decision, input and knowledge-source IDs are local to it."""

    DT_FORMAT = '%Y-%m-%dT%H:%M:%S'

    def __init__(self, p, node, nsmap, svg=None, filename=None, source_xml=None):
        """
        Constructor.

        :param p: the owning BpmnParser instance
        :param node: the XML node for the DMN document
        :param svg: the SVG representation of this process as a string
          (optional)
        :param filename: the source BMN filename (optional)
        """
        super().__init__(node, nsmap, filename=filename)

        self.parser = p
        self.node = node
        self.decision = None
        self.svg = svg
        self.filename = filename
        self._index_elements(source_xml)

    def _index_elements(self, source_xml=None):
        if source_xml is None:
            source_xml = etree.tostring(self.node.getroottree(), encoding='unicode')
        self.source = DmnSource(source_xml, self.filename)
        self.namespace = self.node.get('namespace', '')
        self._source_digest = self.source_digest
        self.decisions = {}
        self.input_data = {}
        self.knowledge_sources = {}
        self.business_knowledge = {}
        kinds = {'decision': self.decisions, 'inputData': self.input_data, 'knowledgeSource': self.knowledge_sources,
                 'businessKnowledgeModel': self.business_knowledge}
        seen = set()
        for element in self.node.iterchildren(f'{{{self.nsmap["dmn"]}}}*'):
            index = kinds.get(etree.QName(element).localname)
            if index is not None:
                key = self._id(element)
                if key in seen:
                    raise ValidationException(f'Ambiguous DMN element ID {key!r} in {self.namespace!r}',
                                              node=element, file_name=self.filename)
                seen.add(key)
                index[key] = element

    def parse(self, *, legacy=True):
        if self.source_digest != self._source_digest:
            self._index_elements()
        if len(self.decisions) != 1:
            message = 'Multiple decisions require an approved standards binding' if self.decisions else 'No decisions found'
            raise ValidationException(message, node=self.node, file_name=self.filename)
        decision = next(iter(self.decisions.values()))
        self.decision = self._parse_decision(decision, legacy)

    @property
    def bpmn_id(self):
        """
        Returns the process ID
        """
        return self._id(self.xpath('dmn:decision[1]')[0])

    def get_name(self):
        """
        Returns the process name (or ID, if no name is included in the file)
        """
        return self.xpath('dmn:decision[1]')[0].get('name')

    def _parse_decision(self, decision_element, legacy):
        decision = Decision(self._id(decision_element), decision_element.get('name', ''))
        decision.decisionTables = [self._parse_table(decision, table, legacy=legacy)
                                   for table in decision_element.findall('dmn:decisionTable', self.nsmap)]
        return decision

    def legacy_engine(self, node=None):
        self.parse()
        if not self.decision.decisionTables:
            raise ValidationException('Legacy execution requires a decision table', node=node, file_name=self.filename)
        return DMNEngine(self.decision.decisionTables[0])

    def bind(self, decision_id, output_path, cancelled=None, *, result_format='json'):
        """Compile only the decisions reachable from a host-approved root in this document."""
        if self.source_digest != self._source_digest:
            raise ValueError('The DMN document changed. Add the revised document before binding it.')
        compiled, visiting = {}, []
        graph = self.decisions[decision_id].find('dmn:informationRequirement/dmn:requiredDecision', self.nsmap) is not None

        def compile_element(key):
            if key in compiled:
                return compiled[key]
            if key in visiting:
                kind = 'Knowledge requirement' if key in self.business_knowledge else 'Decision'
                raise ValueError(kind + ' cycle: ' + ' -> '.join(visiting + [key]))
            if len(compiled) + len(visiting) >= 128:
                raise ValueError(f'Decision {decision_id!r}: graph exceeds 128 decisions and knowledge models in total')
            visiting.append(key)
            node = self.business_knowledge[key] if key in self.business_knowledge else self.decisions[key]
            functions = {}
            for requirement in node.findall('dmn:knowledgeRequirement', self.nsmap):
                target = requirement.find('dmn:requiredKnowledge', self.nsmap)
                if target is None:
                    raise ValueError(f'DMN element {key!r}: expected a required knowledge model')
                ref = self._local_reference(target, self.business_knowledge, key)
                name = self.business_knowledge[ref].get('name')
                if not name or name in functions:
                    raise ValueError(f'DMN element {key!r}: ambiguous function name {name!r}')
                functions[name] = compile_element(ref)
            if key in self.business_knowledge:
                feel.check_language(self.node.get('expressionLanguage'))
                logic = node.find('dmn:encapsulatedLogic', self.nsmap)
                if logic is None:
                    raise ValueError(f'Business knowledge model {key!r} has no function definition')
                compiled[key] = bind_knowledge_model(logic, node.find('dmn:variable', self.nsmap), functions)
                visiting.pop()
                return compiled[key]
            dependencies, inputs = {}, {}
            for target, ref, is_decision in self._requirements(node):
                variable = target.find('dmn:variable', self.nsmap)
                name = (variable.get('name') if variable is not None else None) or target.get('name') or ref
                if name in dependencies or name in inputs or name in functions:
                    raise ValueError(f'Decision {key!r}: ambiguous input name {name!r}')
                if is_decision:
                    dependencies[name] = compile_element(ref)
                else:
                    inputs[name] = variable.get('typeRef') if variable is not None else None
            logic = decision_logic(node)
            if etree.QName(logic).localname == 'decisionTable':
                definition = self._parse_table(Decision(key, node.get('name', '')), logic)
                required = inputs if graph or inputs else None
            else:
                try:
                    feel.check_language(self.node.get('expressionLanguage'))
                    for kind in inputs.values():
                        if kind and kind != 'Any' and kind not in TYPES:
                            raise ValueError(f'Unsupported boxed input type {kind!r}')
                    scope = inputs.keys() | dependencies.keys() | functions.keys()
                    expression = compile_box(logic, node.find('dmn:variable', self.nsmap), scope)
                except ValueError as exc:
                    raise ValueError(f'Decision {key!r}: {exc}') from exc
                definition = BoxedExpression(key, self.namespace, self.source, self._source_digest, expression)
                required = inputs
            bound = StandardsDecision(definition, output_path, cancelled, dependencies=dependencies,
                                      required_inputs=required, functions=functions, result_format=result_format)
            compiled[key] = bound
            visiting.pop()
            return bound

        return compile_element(decision_id)

    def _local_reference(self, element, index, owner):
        href = element.get('href', '')
        document, fragment, key = href.rpartition('#')
        if (not fragment or document not in ('', self.namespace, self.filename) or key not in index
                or element.xpath('ancestor-or-self::*[@xml:base]')):
            kind = etree.QName(element).localname
            raise ValueError(f'Decision {owner!r}: cannot resolve {kind} {href!r} in the approved model')
        return key

    def _requirements(self, decision):
        for requirement in decision.findall('dmn:informationRequirement', self.nsmap):
            refs = requirement.xpath('dmn:requiredDecision|dmn:requiredInput', namespaces=self.nsmap)
            if len(refs) != 1:
                raise ValueError(f'Decision {self._id(decision)!r}: expected one information requirement target')
            reference = refs[0]
            kind = etree.QName(reference).localname
            is_decision = kind == 'requiredDecision'
            index = self.decisions if is_decision else self.input_data
            key = self._local_reference(reference, index, self._id(decision))
            yield index[key], key, is_decision

    def _id(self, node):
        # An XPath locator is local to this XML revision. '@' cannot start an XML ID.
        if 'id' in node.attrib:
            return node.get('id')
        return f'@{self._source_digest or self.source_digest}:{etree.ElementTree(self.node).getpath(node)}'

    @property
    def source_digest(self):
        return sha256(etree.tostring(self.node, encoding='utf-8', with_tail=False)).hexdigest()

    def _text(self, node, path, default=None):
        child = node.find(path, self.nsmap)
        return child.text if child is not None else default

    def _expression(self, node, path):
        child = node.find(path, self.nsmap)
        if child is None:
            return None, None
        return self._text(child, 'dmn:text'), child.get('expressionLanguage')

    def _parse_table(self, decision, table, *, legacy=False):
        inputs, outputs, rows, annotations = [], [], [], []
        for element in table:
            if not isinstance(element.tag, str):
                continue
            tag = etree.QName(element).localname
            if tag == 'input':
                inputs.append(self._parse_input(element))
            elif tag == 'output':
                outputs.append(self._parse_output(element))
            elif tag == 'annotation':
                annotations.append(element.get('name'))
            elif tag == 'rule':
                rows.append(self._parse_rule(element, inputs, outputs, len(rows) + 1, decision.id, legacy))
            elif tag not in ('description', 'extensionElements'):
                raise ValidationException(f'Unknown type in decision table: {element.tag!r}',
                                          node=element, file_name=self.filename)
        try:
            return DecisionTable(
                self._id(table), table.get('name', ''), table.get('hitPolicy', 'UNIQUE').upper(),
                tuple(inputs), tuple(outputs), tuple(rows), decision_id=decision.id,
                decision_name=decision.name, model_namespace=self.node.get('namespace'),
                source=self.source, source_digest=self._source_digest, expression_language=self.node.get('expressionLanguage'),
                aggregation=table.get('aggregation'), description=self._text(table, 'dmn:description', ''),
                annotations=tuple(annotations))
        except ValueError as exc:
            raise ValidationException(str(exc), node=table, file_name=self.filename) from exc

    def _parse_input(self, node):
        expression = node.find('dmn:inputExpression', self.nsmap)
        values, values_language = self._expression(node, 'dmn:inputValues')
        return Input(
            self._id(node), node.get('label', ''), node.get('name', ''),
            self._text(node, 'dmn:inputExpression/dmn:text'),
            expression.get('typeRef', '') if expression is not None else None,
            input_values=values, values_language=values_language,
            expression_language=expression.get('expressionLanguage') if expression is not None else None,
            description=self._text(node, 'dmn:description', ''))

    def _parse_output(self, node):
        values, values_language = self._expression(node, 'dmn:outputValues')
        default, default_language = self._expression(node, 'dmn:defaultOutputEntry')
        return Output(
            self._id(node), node.get('label', ''), node.get('name', ''), node.get('typeRef', ''),
            output_values=values, default_output_entry=default,
            values_language=values_language, default_language=default_language,
            description=self._text(node, 'dmn:description', ''))

    def _parse_rule(self, node, inputs, outputs, position, decision_id, legacy):
        rule_id = self._id(node)

        def cells(kind, columns):
            entries = node.findall(f'dmn:{kind}Entry', self.nsmap)
            if len(entries) > len(columns):
                extra = self._id(entries[len(columns)])
                raise ValidationException(
                    f"Decision {decision_id!r}, row {rule_id!r}: no {kind} column for cell {extra!r}",
                    node=node, file_name=self.filename)
            return zip(entries, columns)

        return Rule(
            rule_id, position, self._text(node, 'dmn:description', ''),
            tuple(self._input_entry(entry, col) for entry, col in cells('input', inputs)),
            tuple(self._output_entry(entry, col, legacy) for entry, col in cells('output', outputs)),
            tuple(self._text(entry, 'dmn:text') for entry in node.findall('dmn:annotationEntry', self.nsmap)))

    def _input_entry(self, node, column):
        text = self._text(node, 'dmn:text')
        return InputEntry(self._id(node), column, self._text(node, 'dmn:description', ''),
                          (None if text == '-' else text,), text, node.get('expressionLanguage'))

    def _output_entry(self, node, column, legacy):
        text = self._text(node, 'dmn:text', '')
        if text and legacy:
            try:
                ast.parse(text)
            except (SyntaxError, ValueError) as exc:
                language = node.get('expressionLanguage') or self.node.get('expressionLanguage')
                detail = f" Legacy execution expects Python. This expression declares {language!r}." if language else ""
                raise ValidationException(f"Malformed Output Expression '{text}'.{detail} {exc} ",
                                          node=node, file_name=self.filename) from exc
        return OutputEntry(self._id(node), column, self._text(node, 'dmn:description', ''),
                           text, node.get('expressionLanguage'))
