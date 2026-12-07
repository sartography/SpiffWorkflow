# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Compile DMN boxes into the same bounded FEEL expressions used in decision tables."""

from itertools import islice

from lxml import etree

from ..engine import feel
from ..engine.feel_values import RecordType, TYPES


def _children(node, skip=()):
    ignored = {'description', 'extensionElements', *skip}
    for child in node.iterchildren('{%s}*' % etree.QName(node).namespace):
        if etree.QName(child).localname not in ignored:
            yield child


def _one_expression(node, skip=()):
    expressions = list(_children(node, skip))
    if len(expressions) != 1:
        raise ValueError(f'Expected one expression in {etree.QName(node).localname}')
    return expressions[0]


def decision_logic(node):
    metadata = ('question', 'allowedAnswers', 'variable', 'informationRequirement', 'knowledgeRequirement',
                'authorityRequirement', 'supportedObjective', 'impactedPerformanceIndicator', 'decisionMaker',
                'decisionOwner', 'usingProcess', 'usingTask')
    expressions = list(_children(node, metadata))
    if len(expressions) != 1:
        raise ValueError('Expected one decision expression')
    return expressions[0]


def _typed(expression, variable, resolve_type):
    kind = resolve_type(variable.get('typeRef')) if variable is not None else None
    if not kind or kind == 'Any':
        return expression
    if not isinstance(kind, RecordType) and kind not in TYPES:
        raise ValueError(f'Unsupported boxed expression type {kind!r}')
    return ('typed', expression, kind)


def _name(variable, attribute='name'):
    name = variable.get(attribute, '')
    if not name.strip() or len(name) > 256:
        raise ValueError('Expected a nonempty boxed expression name of up to 256 characters')
    return name


def compile_box(node, variable, names, resolve_type, compile_table, *, bfeel=False):
    def typed(expression, variable):
        return _typed(expression, variable, resolve_type)

    if next(islice(node.iter(), 2048, None), None) is not None:
        raise ValueError('Boxed expression exceeds the size limit')

    def compile_node(element, scope, depth, filter_fields=False):
        if depth > 32:
            raise ValueError('Boxed expression exceeds the nesting limit')

        def child(node, names=scope, *, fields=filter_fields):
            return compile_node(node, names, depth + 1, fields)

        tag = etree.QName(element).localname
        ns = '{%s}' % etree.QName(element).namespace
        if tag == 'literalExpression':
            language = element.get('expressionLanguage')
            expression = feel.expression(element.findtext(ns + 'text'), scope, filter_fields=filter_fields,
                                         bfeel=bfeel if language is None else feel.check_language(language))
        elif tag in ('encapsulatedLogic', 'functionDefinition'):
            if element.get('kind', 'FEEL') != 'FEEL':
                raise ValueError('Only FEEL function definitions are supported')
            formal = feel.parameters((_name(param), resolve_type(param.get('typeRef')))
                                     for param in element.iterchildren(ns + 'formalParameter'))
            body = _one_expression(element, ('formalParameter',))
            local = set(scope) | {name for name, _ in formal}
            return ('function', formal, typed(child(body, local), element))
        elif tag == 'invocation':
            target = child(_one_expression(element, ('binding',)))
            bindings = {}
            for binding in element.iterchildren(ns + 'binding'):
                parameter = binding.find(ns + 'parameter')
                if parameter is None:
                    raise ValueError('Expected an invocation parameter')
                name = _name(parameter)
                if name in bindings:
                    raise ValueError('Invocation bindings need distinct parameter names')
                argument = _one_expression(binding, ('parameter',))
                bindings[name] = child(argument)
            expression = ('call', target, tuple(bindings.values()), tuple(bindings))
        elif tag in ('conditional', 'filter', 'for', 'some', 'every'):
            def part(name, names=scope, *, fields=filter_fields):
                wrapper = element.find(ns + name)
                if wrapper is None:
                    raise ValueError(f'Expected {name!r} in boxed {tag}')
                return typed(child(_one_expression(wrapper), names, fields=fields), wrapper)

            if tag == 'conditional':
                expression = ('conditional', *(part(name) for name in ('if', 'then', 'else')))
            else:
                name = 'item' if tag == 'filter' else _name(element, 'iteratorVariable')
                predicate = {'filter': 'match', 'for': 'return', 'some': 'satisfies', 'every': 'satisfies'}[tag]
                body = part(predicate, set(scope) | {name}, fields=filter_fields or tag == 'filter')
                expression = (tag, part('in'), name, body)
                if tag in ('some', 'every'):
                    expression += (bfeel,)
        elif tag == 'decisionTable':
            expression = ('table', compile_table(element, scope))
        elif tag == 'list':
            expression = ('list', *(child(item) for item in _children(element)))
        elif tag == 'context':
            entries, local = {}, set(scope)
            for entry in _children(element):
                variable = entry.find(ns + 'variable')
                name = _name(variable) if variable is not None else None
                if name in entries or None in entries:
                    raise ValueError('Context entries need distinct names and only the final entry can be unnamed')
                children = list(_children(entry, ('variable',)))
                if entry.tag != ns + 'contextEntry' or len(children) != 1:
                    raise ValueError('Expected one expression per context entry')
                entries[name] = typed(child(children[0], local), variable)
                if name is not None:
                    local.add(name)
            expression = ('context', *entries.items())
        elif tag == 'relation':
            columns = {}
            for column in element.iterchildren(ns + 'column'):
                name = _name(column)
                if name in columns:
                    raise ValueError('Relation column names must be distinct')
                columns[name] = column
            rows = []
            for row in _children(element, ('column',)):
                cells = list(_children(row))
                if row.tag != ns + 'row' or len(cells) != len(columns):
                    raise ValueError('Expected one relation cell per column')
                fields = [(name, typed(child(cell), column))
                          for (name, column), cell in zip(columns.items(), cells)]
                rows.append(('row', *fields))
            expression = ('list', *rows)
        else:
            raise ValueError(f'Unsupported boxed expression {tag!r}')
        return typed(expression, element)

    return typed(compile_node(node, names, 0), variable)
