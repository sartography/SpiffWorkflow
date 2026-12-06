# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Compile DMN boxes into the same bounded FEEL expressions used in decision tables."""

from itertools import islice

from lxml import etree

from ..engine import feel
from ..engine.feel_values import TYPES


def _children(node, skip=()):
    ignored = {'description', 'extensionElements', *skip}
    for child in node.iterchildren('{%s}*' % etree.QName(node).namespace):
        if etree.QName(child).localname not in ignored:
            yield child


def decision_logic(node):
    metadata = ('question', 'allowedAnswers', 'variable', 'informationRequirement', 'knowledgeRequirement',
                'authorityRequirement', 'supportedObjective', 'impactedPerformanceIndicator', 'decisionMaker',
                'decisionOwner', 'usingProcess', 'usingTask')
    expressions = list(_children(node, metadata))
    if len(expressions) != 1:
        raise ValueError('Expected one decision expression')
    return expressions[0]


def _typed(expression, variable):
    kind = variable.get('typeRef') if variable is not None else None
    if not kind or kind == 'Any':
        return expression
    if kind not in TYPES:
        raise ValueError(f'Unsupported boxed expression type {kind!r}')
    return ('typed', expression, kind)


def _name(variable):
    name = variable.get('name', '')
    if not name.strip() or len(name) > 256:
        raise ValueError('Expected a nonempty boxed expression name of up to 256 characters')
    return name


def compile_box(node, variable, names):
    if next(islice(node.iter(), 2048, None), None) is not None:
        raise ValueError('Boxed expression exceeds the size limit')

    def compile_node(element, scope, depth):
        if depth > 32:
            raise ValueError('Boxed expression exceeds the nesting limit')
        tag = etree.QName(element).localname
        ns = '{%s}' % etree.QName(element).namespace
        if tag == 'literalExpression':
            feel.check_language(element.get('expressionLanguage'))
            expression = feel.expression(element.findtext(ns + 'text'), scope)
        elif tag == 'list':
            expression = ('list', *(compile_node(child, scope, depth + 1) for child in _children(element)))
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
                entries[name] = _typed(compile_node(children[0], local, depth + 1), variable)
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
                fields = [(name, _typed(compile_node(cell, scope, depth + 1), column))
                          for (name, column), cell in zip(columns.items(), cells)]
                rows.append(('row', *fields))
            expression = ('list', *rows)
        else:
            raise ValueError(f'Unsupported boxed expression {tag!r}')
        return _typed(expression, element)

    return _typed(compile_node(node, names, 0), variable)
