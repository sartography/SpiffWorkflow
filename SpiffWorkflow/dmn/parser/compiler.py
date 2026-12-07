# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Compile a decision or service in the scope of its declared requirements."""

from lxml import etree

from ..engine import feel
from ..engine.feel_values import RecordType, TYPES
from ..engine.standards import BoxedExpression, DecisionService, StandardsDecision
from ..specs.model import Decision
from .boxed import compile_box, decision_logic


class DecisionCompiler:
    def __init__(self, root, key, output_path, cancelled, result_format, graph):
        self.root = root
        self.key = key
        self.output_path = output_path
        self.cancelled = cancelled
        self.result_format = result_format
        self.graph = graph
        self.compiled = {}
        self.visiting = []
        self.service_inputs = None
        decision = root.decisions.get(key)
        self.explicit_inputs = (decision is None or
                                decision.find('dmn:informationRequirement/dmn:requiredDecision', root.nsmap) is not None)

    def reference(self, model, element, kind, owner):
        if self.graph:
            target, key, alias = self.graph.reference(model, element, kind, owner)
        else:
            target, key, alias = model, model._local_reference(element, getattr(model, kind), owner), None
        node = getattr(target, kind)[key]
        variable = node.find('dmn:variable', target.nsmap)
        name = (variable.get('name') if variable is not None else None) or node.get('name') or key
        return target, key, f'{alias}.{name}' if alias else name, variable

    def input_type(self, model, variable):
        kind = variable.get('typeRef') if variable is not None else None
        return self.graph.resolve_type(model, kind) if self.graph else kind

    def box(self, model, key, logic, variable, scope):
        def resolve(kind):
            return self.graph.resolve_type(model, kind) if self.graph else kind

        def table(element, names):
            definition = model._parse_table(Decision(key, key), element)
            return StandardsDecision(definition, self.output_path, required_inputs={}, scope_names=names)

        return compile_box(logic, variable, scope, resolve, table,
                           bfeel=feel.check_language(model.node.get('expressionLanguage')))

    def service(self):
        model, key = self.root, self.key
        service = model.services[key]
        inputs, outputs, output_types, selected = {}, {}, {}, set()
        self.service_inputs = {}

        def interface_type(target, variable):
            value_type = self.input_type(target, variable)
            if value_type and value_type != 'Any' and not isinstance(value_type, RecordType) and value_type not in TYPES:
                raise ValueError(f'Service {key!r}: unsupported interface type {value_type!r}')
            return value_type

        for tag, kind in (('inputData', 'input_data'), ('inputDecision', 'decisions'),
                          ('encapsulatedDecision', 'decisions'), ('outputDecision', 'decisions')):
            for ref in service.findall('dmn:' + tag, model.nsmap):
                target, ident, name, variable = self.reference(model, ref, kind, key)
                identity = target, ident
                if identity in selected:
                    raise ValueError(f'Service {key!r}: duplicate or overlapping interface reference {ident!r}')
                selected.add(identity)
                if tag in ('inputData', 'inputDecision'):
                    if name in inputs:
                        raise ValueError(f'Service {key!r}: ambiguous input {name!r}')
                    inputs[name] = interface_type(target, variable)
                    self.service_inputs[identity] = name
                elif tag == 'outputDecision':
                    if name in outputs or name in inputs:
                        raise ValueError(f'Service {key!r}: ambiguous output {name!r}')
                    outputs[name] = identity
                    output_types[name] = interface_type(target, variable)
        if not outputs:
            raise ValueError(f'Service {key!r} needs a public output decision')
        dependencies = {name: self.compile(*identity) for name, identity in outputs.items()}
        expression = ('row', *((name, ('typed', ('name', name), kind)) for name, kind in output_types.items()))
        definition = BoxedExpression(key, model.namespace, model.source, model._source_digest, expression,
                                     model.node.get('expressionLanguage'))
        return DecisionService(definition, self.output_path, self.cancelled, dependencies=dependencies,
                               required_inputs=inputs, result_format=self.result_format, output_types=output_types)

    def compile(self, model, key):
        identity = model, key
        if identity in self.compiled:
            return self.compiled[identity]
        if identity in self.visiting:
            kind = 'Knowledge requirement' if key in model.business_knowledge else 'Decision'
            raise ValueError(kind + ' cycle: ' + ' -> '.join(k for _, k in self.visiting + [identity]))
        if len(self.compiled) + len(self.visiting) >= 128:
            raise ValueError(f'Decision {self.key!r}: graph exceeds 128 decisions and knowledge models in total')
        self.visiting.append(identity)
        node = model.business_knowledge[key] if key in model.business_knowledge else model.decisions[key]
        functions = {}
        for requirement in node.findall('dmn:knowledgeRequirement', model.nsmap):
            ref = requirement.find('dmn:requiredKnowledge', model.nsmap)
            if ref is None:
                raise ValueError(f'DMN element {key!r}: expected a required knowledge model')
            target, ident, name, _ = self.reference(model, ref, 'business_knowledge', key)
            if name in functions:
                raise ValueError(f'DMN element {key!r}: ambiguous function name {name!r}')
            functions[name] = self.compile(target, ident)
        if key in model.business_knowledge:
            logic = node.find('dmn:encapsulatedLogic', model.nsmap)
            if logic is None:
                raise ValueError(f'Business knowledge model {key!r} has no function definition')
            _, formal, body = self.box(model, key, logic, None, functions.keys())
            kind = self.input_type(model, node.find('dmn:variable', model.nsmap))
            if kind and kind != 'Any':
                if not isinstance(kind, RecordType) and kind not in TYPES:
                    raise ValueError(f'Unsupported boxed expression type {kind!r}')
                body = ('typed', body, kind)
            result = feel.Function(formal, body, functions)
        else:
            result = self.decision(model, key, node, functions)
        self.compiled[identity] = result
        self.visiting.pop()
        return result

    def decision(self, model, key, node, functions):
        dependencies, inputs, arguments = {}, {}, {}
        for requirement in node.findall('dmn:informationRequirement', model.nsmap):
            refs = requirement.xpath('dmn:requiredDecision|dmn:requiredInput', namespaces=model.nsmap)
            if len(refs) != 1:
                raise ValueError(f'Decision {key!r}: expected one information requirement target')
            is_decision = etree.QName(refs[0]).localname == 'requiredDecision'
            kind = 'decisions' if is_decision else 'input_data'
            target, ident, name, variable = self.reference(model, refs[0], kind, key)
            if name in dependencies or name in inputs or name in functions:
                raise ValueError(f'Decision {key!r}: ambiguous input name {name!r}')
            if is_decision and (self.service_inputs is None or (target, ident) not in self.service_inputs):
                dependencies[name] = self.compile(target, ident)
            else:
                inputs[name] = self.input_type(target, variable)
                if self.service_inputs is not None:
                    if (target, ident) not in self.service_inputs:
                        raise ValueError(f'Service {self.key!r}: undeclared service input {name!r}')
                    arguments[name] = self.service_inputs[target, ident]
        logic = decision_logic(node)
        if etree.QName(logic).localname == 'decisionTable':
            definition = model._parse_table(Decision(key, node.get('name', '')), logic)
            required = inputs if self.explicit_inputs or inputs else None
        else:
            try:
                for kind in inputs.values():
                    if kind and kind != 'Any' and not isinstance(kind, RecordType) and kind not in TYPES:
                        raise ValueError(f'Unsupported boxed input type {kind!r}')
                scope = inputs.keys() | dependencies.keys() | functions.keys()
                expression = self.box(model, key, logic, node.find('dmn:variable', model.nsmap), scope)
            except ValueError as exc:
                raise ValueError(f'Decision {key!r}: {exc}') from exc
            definition = BoxedExpression(key, model.namespace, model.source, model._source_digest, expression,
                                         model.node.get('expressionLanguage'))
            required = inputs
        return StandardsDecision(definition, self.output_path, self.cancelled, dependencies=dependencies,
                                 required_inputs=required, functions=functions, result_format=self.result_format,
                                 input_arguments=arguments)
