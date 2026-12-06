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
from functools import cached_property

from lxml import etree

from ...bpmn.parser.util import full_tag
from ...bpmn.parser.ValidationException import ValidationException

from ...bpmn.parser.BpmnParser import BpmnParser
from ...dmn.parser.DMNParser import DMNParser
from .xml import SCHEMAS, read_dmn_xml, validate_dmn_tree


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
            for key in (*model.decisions, *model.services):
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
            if legacy and not qualifier and all(key in model.decisions and len(model.decisions) == 1 for _, model in matches):
                # The legacy registry used the last single-decision file added for this ID.
                source, model = matches[-1]
                return (source, key), model
            sources = ', '.join(str(model.filename or model.namespace) for _, model in matches)
            raise ValidationException(f'Ambiguous DMN decision {ref!r} in {sources}', node=node)
        source, model = matches[0]
        return (source, key), model

    def bind_dmn(self, decision_ref, output_path, *, cancelled=None, result_format='json', catalog=None):
        """Compile a host-approved XML revision and bind it to a tuple of workflow keys.

        Call after adding the trusted DMN and before building the workflow spec.
        The saved process definition retains this revision and its output path.
        """
        identity, model = self._resolve_decision(decision_ref)
        key = identity[1]
        decision = model.bind(key, output_path, cancelled, result_format=result_format, catalog=catalog)
        self._bound_decisions[identity] = decision
        # A changed registry must never switch an approved reference back to Python.
        self._standards_refs.add(key)
        self._standards_refs.update(f'{qualifier}#{key}' for qualifier in (model.namespace, model.filename) if qualifier)
        self._invalidate_callers(model)
        return decision

    def _resolve_service(self, reference):
        qualifier, _, key = reference.rpartition('#')
        matches = [(model, ident) for model in self._dmn_models.values()
                   if not qualifier or qualifier in (model.namespace, model.filename)
                   for ident, node in model.services.items() if key == ident or key == node.get('name')]
        if len(matches) != 1:
            raise ValueError(f'Expected one named DMN decision service for {reference!r}, found {len(matches)}')
        return matches[0]

    def bind_dmn_service(self, reference, output_path, *, catalog=None, cancelled=None, result_format='typed'):
        """Bind a service by ID or name, optionally qualified by its namespace or logical filename."""
        model, ident = self._resolve_service(reference)
        return self.bind_dmn(f'{model.filename or model.namespace}#{ident}', output_path, catalog=catalog,
                             cancelled=cancelled, result_format=result_format)

    def invoke_dmn_service(self, reference, inputs, *, catalog=None, cancelled=None):
        """Return the service's public outputs as JSON-compatible typed FEEL values."""
        model, ident = self._resolve_service(reference)
        service = model.bind(ident, ('result',), cancelled, result_format='typed', catalog=catalog)
        return service.invoke(inputs)

    def get_engine(self, decision_ref, node):
        standards = (decision_ref or '').removeprefix('#') in self._standards_refs
        identity, dmn_parser = self._resolve_decision(decision_ref, node, legacy=not standards)
        if identity in self._bound_decisions:
            decision = self._bound_decisions[identity]
            if (dmn_parser.source_digest != decision.definition.source_digest or
                    decision.model_graph and not decision.model_graph.current()):
                raise ValueError(f"Decision {decision_ref!r} changed after host approval")
            return decision
        if standards:
            raise ValueError(f'Decision {decision_ref!r} changed after host approval')
        if identity[1] in dmn_parser.services:
            raise ValueError(f'Decision service {decision_ref!r} requires host approval')
        return dmn_parser.legacy_engine(node)

    def _invalidate_callers(self, model):
        # Existing workflows keep their spec. Only a new lookup builds a replacement.
        for process in self.process_parsers.values():
            if process.spec is None:
                continue
            for task in process.xpath('.//bpmn:businessRuleTask'):
                parser_cls, _ = self._get_parser_class(task.tag)
                qualifier, _, key = (parser_cls.get_decision_ref(task) or '').rpartition('#')
                if (key in model.decisions or key in model.services) and (not qualifier or qualifier in (model.namespace, model.filename)):
                    process.spec = None
                    break

    def add_dmn_xml(self, node, filename=None):
        """Add a trusted, pre-parsed tree. Use add_dmn_str for external XML."""
        if self.validator:
            validate_dmn_tree(node, self.dmn_schemas, filename)
        self._add_dmn_tree(node, filename)

    def _add_dmn_tree(self, node, filename, source_xml=None):
        if source_xml is not None and not isinstance(source_xml, str):
            source_xml = source_xml.decode(node.getroottree().docinfo.encoding)
        namespaces = self.namespaces.copy()
        namespaces.update(node.nsmap)
        namespaces.pop(None, None)
        namespaces['dmn'] = etree.QName(node).namespace
        model = DMNParser(self, node, namespaces, filename=str(filename) if filename is not None else None, source_xml=source_xml)
        if not (model.decisions or model.services or model.business_knowledge or model.item_definitions
                or model.input_data or node.find('dmn:import', namespaces) is not None):
            raise ValidationException('No decisions found', node=node, file_name=filename)
        source = model.filename or (model.namespace, node.get('id') or model.bpmn_id)
        previous = self._dmn_models.pop(source, None)
        if previous is not None:
            self._invalidate_callers(previous)
            for identity, bound in list(self._bound_decisions.items()):
                if bound.model_graph and previous in bound.model_graph.models.values():
                    self._invalidate_callers(bound.model_graph.root)
                    del self._bound_decisions[identity]
        self._dmn_models[source] = model
        self.__dict__.pop('_decisions_by_id', None)
        self._invalidate_callers(model)
        return model

    def add_dmn_file(self, filename, *, import_namespaces=()):
        """
        Add the given DMN filename to the parser's set.
        """
        self.add_dmn_files([filename], import_namespaces=import_namespaces)

    def add_dmn_files_by_glob(self, g, *, import_namespaces=()):
        """
        Add all filenames matching the provided pattern (e.g. *.bpmn) to the
        parser's set.
        """
        self.add_dmn_files(glob.glob(g), import_namespaces=import_namespaces)

    def add_dmn_files(self, filenames, *, import_namespaces=()):
        """
        Add all filenames in the given list to the parser's set.
        """
        for filename in filenames:
            with open(filename, 'rb') as f:
                self.add_dmn_io(f, filename=filename, import_namespaces=import_namespaces)

    def add_dmn_io(self, file_like_object, filename=None, *, import_namespaces=()):
        """
        Add the given DMN file like object to the parser's set.
        """
        self.add_dmn_str(file_like_object.read(), filename, import_namespaces=import_namespaces)

    def add_dmn_str(self, dmn_str, filename=None, *, import_namespaces=()):
        """
        Add the given DMN string to the parser's set.
        """
        node = read_dmn_xml(dmn_str, filename, schemas=self.dmn_schemas, import_namespaces=import_namespaces)
        return self._add_dmn_tree(node, filename, dmn_str)

    def get_dependencies(self):
        return self.process_dependencies.union(self.dmn_dependencies)

    def get_dmn_dependencies(self):
        return self.dmn_dependencies

    def _find_dependencies(self, process):
        super()._find_dependencies(process)
        parser_cls, cls = self._get_parser_class(full_tag('businessRuleTask'))
        for business_rule in process.xpath('.//bpmn:businessRuleTask', namespaces=self.namespaces):
            self.dmn_dependencies.add(parser_cls.get_decision_ref(business_rule))
