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

import glob
import os
from functools import cached_property

from lxml import etree

from ...bpmn.parser.util import full_tag
from ...bpmn.parser.ValidationException import ValidationException

from ...bpmn.parser.BpmnParser import BpmnParser, BpmnValidator
from ...dmn.parser.DMNParser import DMNParser
from ..engine.DMNEngine import DMNEngine

XSD_DIR = os.path.join(os.path.dirname(__file__), 'schema')
SCHEMAS = {
    'http://www.omg.org/spec/DMN/20151101/dmn.xsd': os.path.join(XSD_DIR, 'DMN.xsd'),
    'http://www.omg.org/spec/DMN/20180521/MODEL/': os.path.join(XSD_DIR, 'DMN12.xsd'),
    'https://www.omg.org/spec/DMN/20191111/MODEL/': os.path.join(XSD_DIR, 'DMN13.xsd'),
}


class BpmnDmnParser(BpmnParser):

    def __init__(self, namespaces=None, validator=None, dmn_schemas=None):
        super().__init__(namespaces, validator)
        self.dmn_schemas = dmn_schemas or SCHEMAS
        self._dmn_models = {}
        self.dmn_dependencies = set()
        self._bound_decisions = {}
        self._standards_refs = set()

    @property
    def dmn_parsers(self):
        return {model.bpmn_id: model for model in self._dmn_models.values()}

    @property
    def dmn_parsers_by_name(self):
        return {model.get_name(): model for model in self._dmn_models.values()}

    @cached_property
    def _decisions_by_id(self):
        index = {}
        for source, model in self._dmn_models.items():
            for key in model.decisions:
                index.setdefault(key, []).append((source, model))
        return index

    def get_dmn_model(self, decision_ref):
        """Return the model containing an unambiguous ID or a namespace#ID reference."""
        return self._resolve_decision(decision_ref)[1]

    def _resolve_decision(self, ref, node=None, *, legacy=False):
        qualifier, _, key = (ref or '').rpartition('#')
        matches = [(source, model) for source, model in self._decisions_by_id.get(key, ())
                   if not qualifier or qualifier in (model.namespace, model.filename)]
        if not matches:
            options = ', '.join(self._decisions_by_id)
            raise ValidationException(f'No DMN Diagram available with id "{ref}", Available DMN ids are: {options}', node=node)
        if len(matches) > 1:
            if legacy and not qualifier and all(len(model.decisions) == 1 for _, model in matches):
                # The legacy registry used the last single-decision file added for this ID.
                source, model = matches[-1]
                return (source, key), model
            sources = ', '.join(str(model.filename or model.namespace) for _, model in matches)
            raise ValidationException(f'Ambiguous DMN decision {ref!r} in {sources}', node=node)
        source, model = matches[0]
        return (source, key), model

    def bind_dmn(self, decision_ref, output_path, *, cancelled=None):
        """Compile a host-approved XML revision and bind it to a tuple of workflow keys.

        Call after adding the trusted DMN and before building the workflow spec.
        Pass the returned decision to the serializer to restore this revision.
        """
        identity, model = self._resolve_decision(decision_ref)
        key = identity[1]
        decision = model.bind(key, output_path, cancelled)
        self._bound_decisions[identity] = decision
        # A changed registry must never switch an approved reference back to Python.
        self._standards_refs.add(key)
        self._standards_refs.update(f'{qualifier}#{key}' for qualifier in (model.namespace, model.filename) if qualifier)
        self._invalidate_callers(model)
        return decision

    def get_engine(self, decision_ref, node):
        standards = (decision_ref or '').removeprefix('#') in self._standards_refs
        identity, dmn_parser = self._resolve_decision(decision_ref, node, legacy=not standards)
        if identity in self._bound_decisions:
            decision = self._bound_decisions[identity]
            if dmn_parser.source_digest != decision.decision_table.source_digest:
                raise ValueError(f"Decision {decision_ref!r} changed after host approval")
            return decision
        if standards:
            raise ValueError(f'Decision {decision_ref!r} changed after host approval')
        dmn_parser.parse()
        decision = dmn_parser.decision

        return DMNEngine(decision.decisionTables[0])

    def _invalidate_callers(self, model):
        # Existing workflows keep their spec. Only a new lookup builds a replacement.
        for process in self.process_parsers.values():
            if process.spec is None:
                continue
            for task in process.xpath('.//bpmn:businessRuleTask'):
                parser_cls, _ = self._get_parser_class(task.tag)
                qualifier, _, key = (parser_cls.get_decision_ref(task) or '').rpartition('#')
                if key in model.decisions and (not qualifier or qualifier in (model.namespace, model.filename)):
                    process.spec = None
                    break

    def add_dmn_xml(self, node, filename=None):
        """
        Add the given lxml representation of the DMN file to the parser's set.
        """
        namespaces = self.namespaces.copy()
        namespaces.update(node.nsmap)
        namespaces.pop(None, None)
        namespaces['dmn'] = etree.QName(node).namespace
        # We have to create a dmn validator on the fly, because we support multiple versions
        # If we have a bpmn validator, assume DMN validation should be done as well.
        # I don't like this, but I don't see a better solution.
        schema = self.dmn_schemas.get(namespaces.get('dmn'))
        if self.validator and schema is not None:
            validator = BpmnValidator(schema)
            validator.validate(node, filename)

        model = DMNParser(self, node, namespaces, filename=str(filename) if filename is not None else None)
        if not model.decisions:
            raise ValidationException('No decisions found', node=node, file_name=filename)
        source = model.filename or (model.namespace, node.get('id') or model.bpmn_id)
        previous = self._dmn_models.pop(source, None)
        if previous is not None:
            self._invalidate_callers(previous)
        self._dmn_models[source] = model
        self.__dict__.pop('_decisions_by_id', None)
        self._invalidate_callers(model)

    def add_dmn_file(self, filename):
        """
        Add the given DMN filename to the parser's set.
        """
        self.add_dmn_files([filename])

    def add_dmn_files_by_glob(self, g):
        """
        Add all filenames matching the provided pattern (e.g. *.bpmn) to the
        parser's set.
        """
        self.add_dmn_files(glob.glob(g))

    def add_dmn_files(self, filenames):
        """
        Add all filenames in the given list to the parser's set.
        """
        for filename in filenames:
            with open(filename) as f:
                self.add_dmn_io(f, filename=filename)

    def add_dmn_io(self, file_like_object, filename=None):
        """
        Add the given DMN file like object to the parser's set.
        """
        self.add_dmn_xml(etree.parse(file_like_object).getroot(), filename)

    def add_dmn_str(self, dmn_str, filename=None):
        """
        Add the given DMN string to the parser's set.
        """
        self.add_dmn_xml(etree.fromstring(dmn_str), filename)

    def get_dependencies(self):
        return self.process_dependencies.union(self.dmn_dependencies)

    def get_dmn_dependencies(self):
        return self.dmn_dependencies

    def _find_dependencies(self, process):
        super()._find_dependencies(process)
        parser_cls, cls = self._get_parser_class(full_tag('businessRuleTask'))
        for business_rule in process.xpath('.//bpmn:businessRuleTask', namespaces=self.namespaces):
            self.dmn_dependencies.add(parser_cls.get_decision_ref(business_rule))
