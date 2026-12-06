# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Compile the supported FEEL grammar without using the workflow script engine."""

import json
import re
from decimal import Decimal, DecimalException

from .feel_values import DECIMAL128, Interval, arithmetic, check_type, compare, contains, duration, equal, feel_date, logic


NAME = re.compile(r'[A-Za-z][A-Za-z0-9_]{0,63}')
NUMBER = re.compile(r'(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')
_TOKEN = re.compile(r'\s+|"(?:[^"\\\x00-\x1f]|\\.)*"|' + NUMBER.pattern +
                    r'|[A-Za-z][A-Za-z0-9_]*|\.\.|<=|>=|!=|.', re.DOTALL)
CONSTANTS = {'true': True, 'false': False, 'null': None}
_FEEL_URIS = {f'https://www.omg.org/spec/DMN/{date}/FEEL/' for date in
              ('20191111', '20211108', '20230324', '20240513')}
_ORDER = {'or': 1, 'and': 2, '=': 3, '!=': 3, '<': 3, '<=': 3, '>': 3, '>=': 3, 'in': 3,
          '+': 4, '-': 4, '*': 5, '/': 5}


def check_language(language):
    if language not in (None, 'FEEL', 'feel') and language not in _FEEL_URIS:
        raise ValueError(f'Unsupported decision expression language: {language!r}. Expected FEEL')


class Parser:
    def __init__(self, text, names):
        if not isinstance(text, str) or len(text) > 256:
            raise ValueError('Missing or oversized FEEL expression')
        self.tokens = [token for token in _TOKEN.findall(text) if not token.isspace()]
        if len(self.tokens) > 128:
            raise ValueError('FEEL expression exceeds the token limit')
        self.tokens.append('')
        self.pos = 0
        self.names = names

    @property
    def next(self):
        return self.tokens[self.pos]

    def take(self):
        token = self.next
        if not token:
            raise ValueError('Unexpected end of FEEL expression')
        self.pos += 1
        return token

    def expect(self, token):
        if self.take() != token:
            raise ValueError(f'Expected {token!r} in FEEL expression')

    def expression(self, minimum=1):
        node = self.primary(self.take())
        while self.next == '.':
            self.take()
            key = self.take()
            if not NAME.fullmatch(key):
                raise ValueError('Expected a simple FEEL context key')
            while NAME.fullmatch(self.next) and self.next not in _ORDER:
                key += ' ' + self.take()
            node = ('path', node, key)
        while _ORDER.get(self.next, 0) >= minimum:
            op = self.take()
            node = (op, node, self.expression(_ORDER[op] + 1))
        return node

    def primary(self, token):
        if token in ('-', '+'):
            return ('negative' if token == '-' else 'positive', self.expression(6))
        if token in ('[', '(', ']'):
            if token == '[' and self.next == ']':
                self.take()
                return ('list',)
            first = self.expression()
            if self.next == '..':
                self.take()
                last = self.expression()
                end = self.take()
                if end not in (']', ')', '['):
                    raise ValueError('Expected the end of a FEEL range')
                return ('range', first, last, token == '[', end == ']')
            if token == '(':
                self.expect(')')
                return first
            if token != '[':
                raise ValueError('Expected a FEEL range')
            items = [first]
            while self.next == ',':
                self.take()
                items.append(self.expression())
            self.expect(']')
            return ('list', *items)
        if token in CONSTANTS:
            return ('literal', CONSTANTS[token])
        if NUMBER.fullmatch(token):
            try:
                return ('literal', DECIMAL128.create_decimal(token))
            except DecimalException as exc:
                raise ValueError('FEEL number exceeds decimal128') from exc
        if token.startswith('"'):
            return ('literal', json.loads(token))
        if NAME.fullmatch(token):
            # FEEL uses the longest name in scope, including names with spaces.
            name = token
            for pos in range(self.pos, len(self.tokens)):
                word = self.tokens[pos]
                if not NAME.fullmatch(word):
                    break
                name += ' ' + word
                if name in self.names:
                    token, self.pos = name, pos + 1
            if self.next == '(':
                if token not in ('date', 'duration', 'not'):
                    raise ValueError(f'Unsupported FEEL function {token!r}')
                self.take()
                argument = self.expression()
                self.expect(')')
                return (token, argument)
            if token not in self.names:
                raise ValueError(f'missing information requirement for {token!r}')
            return ('name', token)
        raise ValueError(f'Unsupported FEEL expression at {token!r}')


def expression(text, names):
    parser = Parser(text, names)
    node = parser.expression()
    if parser.next:
        raise ValueError(f'Unexpected FEEL token {parser.next!r}')
    return node


def unary_tests(text, names):
    if text is None:
        return ()
    parser = Parser(text, names)
    if parser.tokens in ([''], ['-', '']):
        return ()
    tests = []
    while True:
        op = parser.take() if parser.next in ('<', '<=', '>', '>=', '=', '!=') else '='
        tests.append((op, parser.expression()))
        if not parser.next:
            return tuple(tests)
        parser.expect(',')


def evaluate(node, scope, spend):
    spend()
    op, *args = node
    if op == 'literal':
        return args[0]
    if op == 'name':
        return scope[args[0]]
    if op == 'list':
        return [evaluate(item, scope, spend) for item in args]
    if op == 'context':
        local = scope.copy()
        result = {}
        for name, entry in args:
            value = evaluate(entry, local, spend)
            if name is None:
                return value
            result[name] = local[name] = value
        return result
    if op == 'row':
        return {name: evaluate(cell, scope, spend) for name, cell in args}
    left = evaluate(args[0], scope, spend)
    if op == 'typed':
        return check_type(left, args[1])
    if op == 'path':
        return left.get(args[1]) if type(left) is dict else None
    if op == 'date':
        return feel_date(left)
    if op == 'duration':
        return duration(left)
    if op == 'not':
        return not left if type(left) is bool else None
    if op in ('positive', 'negative'):
        return (left if op == 'positive' else -left) if type(left) is Decimal else None
    if (op == 'and' and left is False) or (op == 'or' and left is True):
        return left
    right = evaluate(args[1], scope, spend)
    if op == 'range':
        return Interval(left, right, args[2], args[3])
    if op in ('and', 'or'):
        return logic(op, left, right)
    if op == 'in':
        return contains(right, left, spend)
    if op in ('=', '!=', '<', '<=', '>', '>='):
        return relation(op, left, right, spend)
    return arithmetic(op, left, right)


def relation(op, left, right, spend):
    if op in ('=', '!='):
        same = equal(left, right, spend)
        return not same if op == '!=' and same is not None else same
    return compare(op, left, right)


def matches(left, tests, scope, spend):
    for op, node in tests:
        right = evaluate(node, scope, spend)
        if op == '=' and type(right) is Interval:
            result = contains(right, left, spend)
        else:
            result = relation(op, left, right, spend)
        if result is True:
            return True
    return not tests
