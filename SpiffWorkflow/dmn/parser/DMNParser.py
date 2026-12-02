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

from SpiffWorkflow.dmn.specs.model import (
    Decision,
    DecisionTable,
    InputEntry,
    OutputEntry,
    Input,
    Output,
    Rule,
)


class DMNParser(NodeParser):
    """
    Please note this DMN Parser still needs a lot of work.  A few key areas
    that need to be addressed:
    1. it assumes that only one decision table exists within a decision
    2. it is not always name space aware (I fixed the top level, but could be
       cleaner all the way through.
    """

    DT_FORMAT = '%Y-%m-%dT%H:%M:%S'

    def __init__(self, p, node, nsmap, svg=None, filename=None):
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
        self._source_digest = None

    def parse(self, *, legacy=True):
        self._legacy = legacy
        self._source_digest = self.source_digest
        self.decision = self._parse_decision(self.xpath('.//dmn:decision'))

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

    def _parse_decision(self, root):
        decision_elements = list(root)
        if len(decision_elements) == 0:
            raise ValidationException('No decisions found', file_name=self.filename,
                                      node=root)

        if len(decision_elements) > 1:
            raise ValidationException('Multiple decision tables are not current supported.',
                                      file_name=self.filename, node=root)

        decision_element = decision_elements[0]

        decision = Decision(self._id(decision_element), decision_element.get('name', ''))
        decision.decisionTables = [self._parse_table(decision, table)
                                   for table in decision_element.findall('dmn:decisionTable', self.nsmap)]
        return decision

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

    def _parse_table(self, decision, table):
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
                rows.append(self._parse_rule(element, inputs, outputs, len(rows) + 1, decision.id))
            elif tag not in ('description', 'extensionElements'):
                raise ValidationException(f'Unknown type in decision table: {element.tag!r}',
                                          node=element, file_name=self.filename)
        try:
            return DecisionTable(
                self._id(table), table.get('name', ''), table.get('hitPolicy', 'UNIQUE').upper(),
                tuple(inputs), tuple(outputs), tuple(rows), decision_id=decision.id,
                decision_name=decision.name, model_namespace=self.node.get('namespace'),
                source_digest=self._source_digest, expression_language=self.node.get('expressionLanguage'),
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

    def _parse_rule(self, node, inputs, outputs, position, decision_id):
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
            tuple(self._output_entry(entry, col) for entry, col in cells('output', outputs)),
            tuple(self._text(entry, 'dmn:text') for entry in node.findall('dmn:annotationEntry', self.nsmap)))

    def _input_entry(self, node, column):
        text = self._text(node, 'dmn:text')
        return InputEntry(self._id(node), column, self._text(node, 'dmn:description', ''),
                          (None if text == '-' else text,), text, node.get('expressionLanguage'))

    def _output_entry(self, node, column):
        text = self._text(node, 'dmn:text', '')
        if text and self._legacy:
            try:
                ast.parse(text)
            except (SyntaxError, ValueError) as exc:
                raise ValidationException(f"Malformed Output Expression '{text}'. {exc} ",
                                          node=node, file_name=self.filename) from exc
        return OutputEntry(self._id(node), column, self._text(node, 'dmn:description', ''),
                           text, node.get('expressionLanguage'))
