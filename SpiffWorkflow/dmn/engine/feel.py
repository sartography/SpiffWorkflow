# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Compile the supported FEEL grammar without using the workflow script engine."""

import json
import re
from collections import ChainMap
from decimal import Decimal, DecimalException

from .feel_values import (DECIMAL128, TYPES, Function, Interval, RecordType, arithmetic, check_type, compare, contains, duration,
                          equal, feel_date, logic)


NAME = re.compile(r'[A-Za-z][A-Za-z0-9_]{0,63}')
NUMBER = re.compile(r'(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')
_TOKEN = re.compile(r'\s+|"(?:[^"\\\x00-\x1f]|\\.)*"|' + NUMBER.pattern +
                    r'|[A-Za-z][A-Za-z0-9_]*|\.\.|<=|>=|!=|.', re.DOTALL)
CONSTANTS = {'true': True, 'false': False, 'null': None}
_FEEL_URIS = {f'https://www.omg.org/spec/DMN/{date}/FEEL/' for date in
              ('20191111', '20211108', '20230324', '20240513')}
_ORDER = {'or': 1, 'and': 2, '=': 3, '!=': 3, '<': 3, '<=': 3, '>': 3, '>=': 3, 'in': 3,
          '+': 4, '-': 4, '*': 5, '/': 5}
MAX_CALL_DEPTH = 16


def parameters(items):
    result = tuple((name, None if kind == 'Any' else kind) for name, kind in items)
    if len({name for name, _ in result}) != len(result):
        raise ValueError('FEEL function parameters must have distinct names')
    if any(kind and not isinstance(kind, RecordType) and kind not in TYPES for _, kind in result):
        raise ValueError('Unsupported FEEL parameter type')
    return result


def check_language(language):
    if language not in (None, 'FEEL', 'feel') and language not in _FEEL_URIS:
        raise ValueError(f'Unsupported decision expression language: {language!r}. Expected FEEL')


class Parser:
    def __init__(self, text, names, filter_fields=False):
        if not isinstance(text, str) or len(text) > 256:
            raise ValueError('Missing or oversized FEEL expression')
        self.tokens = [token for token in _TOKEN.findall(text) if not token.isspace()]
        if len(self.tokens) > 128:
            raise ValueError('FEEL expression exceeds the token limit')
        self.tokens.append('')
        self.pos = 0
        self.names = names
        self.filter_fields = filter_fields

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
        while self.next in ('.', '('):
            if self.next == '(':
                node = self.call(node)
                continue
            self.take()
            key = self.take()
            if not NAME.fullmatch(key):
                raise ValueError('Expected a simple FEEL context key')
            while NAME.fullmatch(self.next) and self.next not in _ORDER and self.next not in ('then', 'else'):
                key += ' ' + self.take()
            node = ('path', node, key)
        while _ORDER.get(self.next, 0) >= minimum:
            op = self.take()
            node = (op, node, self.expression(_ORDER[op] + 1))
        return node

    def words(self):
        words = []
        while NAME.fullmatch(self.next):
            words.append(self.take())
        if not words:
            raise ValueError('Expected a FEEL name')
        return ' '.join(words)

    def function(self):
        self.expect('(')
        items = []
        if self.next != ')':
            while True:
                name, kind = self.words(), None
                if self.next == ':':
                    self.take()
                    kind = self.words()
                items.append((name, kind))
                if self.next != ',':
                    break
                self.take()
        self.expect(')')
        formal = parameters(items)
        outer = self.names
        self.names = set(outer) | {name for name, _ in formal}
        try:
            return ('function', formal, self.expression())
        finally:
            self.names = outer

    def call(self, target):
        self.expect('(')
        names, arguments = [], []
        if self.next != ')':
            while True:
                start = self.pos
                if NAME.fullmatch(self.next):
                    name = self.words()
                    if self.next == ':':
                        self.take()
                        names.append(name)
                    else:
                        self.pos = start
                arguments.append(self.expression())
                if self.next != ',':
                    break
                self.take()
        self.expect(')')
        if names and (len(names) != len(arguments) or len(set(names)) != len(names)):
            raise ValueError('Use all positional or all distinct named FEEL arguments')
        return ('call', target, tuple(arguments), tuple(names) if names else None)

    def primary(self, token):
        if token == 'function' and self.next == '(':
            return self.function()
        if token == 'if' and token not in self.names:
            condition = self.expression()
            self.expect('then')
            yes = self.expression()
            self.expect('else')
            return ('if', condition, yes, self.expression())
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
                if word == '.' and not name.endswith('.'):
                    name += '.'
                    continue
                if not NAME.fullmatch(word):
                    break
                name += word if name.endswith('.') else ' ' + word
                if name in self.names:
                    token, self.pos = name, pos + 1
            if self.next == '(' and token not in self.names:
                if token not in ('date', 'duration', 'not'):
                    raise ValueError(f'Unsupported FEEL function {token!r}')
                self.take()
                argument = self.expression()
                self.expect(')')
                return (token, argument)
            if token not in self.names:
                if self.filter_fields:
                    while NAME.fullmatch(self.next) and self.next not in _ORDER and self.next not in ('then', 'else'):
                        token += ' ' + self.take()
                    return ('field', token)
                raise ValueError(f'missing information requirement for {token!r}')
            return ('name', token)
        raise ValueError(f'Unsupported FEEL expression at {token!r}')


def expression(text, names, *, filter_fields=False):
    parser = Parser(text, names, filter_fields)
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


def evaluate(node, scope, spend, depth=0, calls=0):
    if depth > 192:
        raise ValueError('FEEL expression nesting limit exceeded')
    spend()

    def child(expression, local=scope):
        return evaluate(expression, local, spend, depth + 1, calls)

    op, *args = node
    if op == 'literal':
        return args[0]
    if op == 'name':
        return scope[args[0]]
    if op == 'field':
        return scope.get(args[0])
    if op == 'function':
        captured = {}
        for name in scope:
            spend()
            captured[name] = scope[name]
        return Function(args[0], args[1], captured)
    if op == 'call':
        target, arguments, names = args
        if calls >= MAX_CALL_DEPTH:
            raise ValueError('FEEL function call depth limit exceeded')

        def operand(expression):
            return evaluate(expression, scope, spend, depth + 1, calls + 1)

        function = operand(target)
        if not isinstance(function, Function):
            raise ValueError('Expected a FEEL function in the invocation')
        local = function.bind(arguments, names, operand)
        return evaluate(function.body, local, spend, depth + 1, calls + 1)
    if op in ('if', 'conditional'):
        condition = child(args[0])
        if op == 'conditional' and type(condition) is not bool:
            raise ValueError('A boxed conditional requires a boolean condition')
        return child(args[1] if condition is True else args[2])
    if op in ('filter', 'for'):
        source, name, body = args
        values = child(source)
        if type(values) is not list:
            values = [values]
        result = []
        for item in values:
            local = ChainMap({name: item}, scope)
            if op == 'filter' and type(item) is dict:
                local = local.new_child(item)
            value = child(body, local)
            if op == 'for':
                result.append(value)
            elif type(value) is not bool:
                raise ValueError('A boxed filter requires a boolean match')
            elif value:
                result.append(item)
        return result
    if op == 'list':
        return [child(item) for item in args]
    if op == 'context':
        local = ChainMap({}, scope)
        result = {}
        for name, entry in args:
            value = child(entry, local)
            if name is None:
                return value
            result[name] = local[name] = value
        return result
    if op == 'table':
        return args[0].evaluate_box(scope, spend)
    if op == 'row':
        return {name: child(cell) for name, cell in args}
    left = child(args[0])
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
    right = child(args[1])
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
