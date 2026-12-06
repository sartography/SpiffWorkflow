# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Resolve named DMN imports exclusively from documents supplied by the host."""

from hashlib import sha256
import json

from ..engine.feel_values import RecordType, TYPES
from .xml import SCHEMAS


class DmnImportError(ValueError):
    def __init__(self, namespace, reason):
        self.namespace = namespace
        super().__init__(f'DMN import {namespace!r}: {reason}')


class ModelGraph:
    """The exact local revisions and import aliases used by a binding."""

    def __init__(self, root, lookup):
        self.root = root
        self.models = {}
        self.versions = {}
        self.aliases = {}
        visiting = set()

        def visit(model):
            namespace = model.namespace
            if namespace in visiting:
                raise DmnImportError(namespace, 'cyclic model imports')
            if namespace in self.models:
                return
            if len(self.models) >= 128:
                raise DmnImportError(namespace, 'more than 128 models in the import graph')
            verified, version = lookup(namespace)
            if verified is not model or model.source_digest != model._source_digest:
                raise DmnImportError(namespace, 'model differs from the approved source')
            self.models[namespace] = model
            self.versions[namespace] = version
            visiting.add(namespace)
            links = {}
            self.aliases[namespace] = links
            for element in model.node.findall('dmn:import', model.nsmap):
                target, alias = element.get('namespace'), element.get('name')
                if element.get('importType') not in SCHEMAS:
                    raise DmnImportError(namespace, 'only DMN model imports are supported')
                if not target or not alias or target in links or alias in links.values():
                    raise DmnImportError(namespace, 'imports require distinct namespaces and names')
                links[target] = alias
                imported, _ = lookup(target)
                visit(imported)
            visiting.remove(namespace)

        visit(root)
        # The source ref covers the logical filename and the full XML, including its import links.
        self.records = {ns: {'ref': model.source.ref, 'version': self.versions[ns]}
                        for ns, model in self.models.items()}
        wire = json.dumps([root.namespace, self.records], sort_keys=True, separators=(',', ':'))
        self.digest = sha256(wire.encode('utf-8')).hexdigest()

    @classmethod
    def from_catalog(cls, root, catalog, files):
        checked = {}

        def lookup(namespace):
            if namespace not in checked:
                approval = catalog.get(namespace)
                if approval is None and namespace == root.namespace:
                    return root, None
                if not isinstance(approval, dict):
                    raise DmnImportError(namespace, 'missing local catalog approval')
                filename, version = approval.get('file'), approval.get('version')
                if not isinstance(filename, str) or not filename or not isinstance(version, str) or not version.strip():
                    raise DmnImportError(namespace, 'expected a logical filename and version')
                model = files.get(filename)
                if model is None or model.namespace != namespace:
                    raise DmnImportError(namespace, 'approved model is absent or has a different namespace')
                if sha256(model.source.xml.encode('utf-8')).hexdigest() != approval.get('approvedSha256'):
                    raise DmnImportError(namespace, 'source differs from its approved digest')
                checked[namespace] = model, version
            return checked[namespace]

        return cls(root, lookup)

    @classmethod
    def restore(cls, root, saved, models):
        if not isinstance(saved, dict) or not isinstance(saved.get('models'), dict):
            raise ValueError('Invalid saved DMN import graph')
        records = saved['models']

        def lookup(namespace):
            record = records.get(namespace)
            if not isinstance(record, dict) or not isinstance(record.get('ref'), str):
                raise DmnImportError(namespace, 'missing saved model')
            model = models.get(record['ref'])
            version = record.get('version')
            if (model is None or model.namespace != namespace or model.source.ref != record['ref']
                    or not (isinstance(version, str) and version.strip() or version is None and model is root)):
                raise DmnImportError(namespace, 'invalid saved revision')
            return model, version

        graph = cls(root, lookup)
        if graph.records != records or graph.digest != saved.get('digest'):
            raise ValueError('Saved DMN import graph does not match its digest')
        return graph

    def check_approval(self, catalog):
        """Recheck a saved/cached graph against the revisions selected for a fresh start."""
        files = {model.filename: model for model in self.models.values()}
        approved = self.from_catalog(self.root, catalog, files)
        for namespace, record in self.records.items():
            if approved.records[namespace] != record:
                raise DmnImportError(namespace, 'saved version differs from the approved revision')

    def resolve_type(self, model, kind):
        if not kind or kind == 'Any' or kind in TYPES:
            return kind
        alias, separator, name = kind.partition('.')
        if separator:
            namespace = next((ns for ns, local in self.aliases[model.namespace].items() if local == alias), None)
            if namespace is None:
                return kind
            model = self.models[namespace]
        else:
            name = alias
        matches = [item for item in model.item_definitions.values() if item.get('name') == name]
        if not matches:
            return kind
        if len(matches) != 1:
            raise ValueError(f'Ambiguous item definition {kind!r}')
        item = matches[0]
        components = item.findall('dmn:itemComponent', model.nsmap)
        if not 1 <= len(components) <= 32 or item.get('isCollection', 'false') != 'false':
            raise ValueError(f'Unsupported item definition {kind!r}')
        fields = {}
        for component in components:
            field = component.get('name')
            field_type = component.findtext('dmn:typeRef', namespaces=model.nsmap)
            if (not field or field in fields or field_type not in TYPES or component.get('isCollection', 'false') != 'false'
                    or component.find('dmn:allowedValues', model.nsmap) is not None):
                raise ValueError(f'Unsupported field of item definition {kind!r}')
            fields[field] = field_type
        return RecordType(name, tuple(fields.items()))

    def current(self):
        return all(model.source_digest == model._source_digest for model in self.models.values())

    def saved(self):
        return {'models': {ns: record.copy() for ns, record in self.records.items()}, 'digest': self.digest}

    def reference(self, model, element, kind, owner):
        document, sep, key = element.get('href', '').rpartition('#')
        if document in ('', model.namespace, model.filename):
            return model, model._local_reference(element, getattr(model, kind), owner), None
        alias = self.aliases[model.namespace].get(document)
        target = self.models.get(document)
        if not sep or not alias or target is None or key not in getattr(target, kind):
            raise DmnImportError(document, f'unknown {kind} reference {key!r} in {owner!r}')
        return target, key, alias
