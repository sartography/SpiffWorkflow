# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""The first FEEL subset for host-approved, unaggregated COLLECT tables."""

import json
import operator
import re
from collections import ChainMap
from time import monotonic
from typing import NamedTuple


_NAME = re.compile(r'[A-Za-z][A-Za-z0-9_]{0,63}')
_INTEGER = re.compile(r'-?(?:0|[1-9][0-9]{0,15})')
_STRING = re.compile(r'"(?:[^"\\\x00-\x1f]|\\["\\])*"')
_COMPARE = {'<': operator.lt, '<=': operator.le, '>': operator.gt, '>=': operator.ge}
_CONSTANTS = {'true': True, 'false': False, 'null': None}
_TYPES = {'number': int, 'boolean': bool, 'string': str}
_FEEL_URIS = {f'https://www.omg.org/spec/DMN/{date}/FEEL/' for date in
              ('20191111', '20211108', '20230324', '20240513')}


class DecisionResult(NamedTuple):
    value: list
    rule_ids: tuple


def _name(text):
    return isinstance(text, str) and _NAME.fullmatch(text) and text not in _CONSTANTS


def _scalar(value, type_ref=None):
    if value is None:
        return value
    kind = type(value)
    if kind not in (bool, int, str) or (type_ref and kind is not _TYPES[type_ref]):
        raise ValueError("Unsupported FEEL value or type")
    if (kind is int and value.bit_length() > 53) or (kind is str and len(value) > 256):
        raise ValueError("FEEL value exceeds the size limit")
    return value


def _operand(text, names):
    """Compile an atom to a lookup or literal. No workflow script engine is involved."""
    if not isinstance(text, str) or len(text) > 256:
        raise ValueError("Missing or oversized FEEL expression")
    text = text.strip()
    if text in names:
        return operator.itemgetter(text)
    if text in _CONSTANTS:
        value = _CONSTANTS[text]
    elif _INTEGER.fullmatch(text):
        value = _scalar(int(text))
    elif _STRING.fullmatch(text):
        value = json.loads(text)
    else:
        raise ValueError("Unsupported FEEL expression")
    return lambda inputs: value


def _unary(text, names):
    if text is not None and len(text) > 256:
        raise ValueError("Oversized FEEL unary test")
    if text is None or text.strip() in ('', '-'):
        return lambda left, inputs: True
    match = re.fullmatch(r'\s*(<=|>=|<|>)?\s*(.*?)\s*', text)
    if match is None:
        raise ValueError("Unsupported FEEL unary test")
    op, atom = match.groups()
    right_operand = _operand(atom, names)

    def test(left, inputs):
        right = right_operand(inputs)
        if op is None:
            return type(left) is type(right) and left == right
        return type(left) in (int, str) and type(left) is type(right) and _COMPARE[op](left, right)

    return test


class StandardsDecision:
    """A compiled table and its trusted workflow destination. Create with bind_dmn()."""

    def __init__(self, table, output_path, cancelled=None, *, dependencies=None, required_inputs=()):
        if not isinstance(output_path, tuple) or not 1 <= len(output_path) <= 16 or not all(map(_name, output_path)):
            raise ValueError("The decision needs a tuple of simple workflow keys")
        if table.hit_policy != 'COLLECT' or table.aggregation:
            raise ValueError("This FEEL subset requires an unaggregated COLLECT table")
        width = len(table.inputs) + len(table.outputs)
        if not table.outputs or width > 32 or len(table.rules) > 1024 or width * len(table.rules) > 16384:
            raise ValueError("Decision table exceeds the supported dimensions")

        def check_language(language):
            if language not in (None, 'FEEL', 'feel') and language not in _FEEL_URIS:
                raise ValueError("Unsupported decision expression language")

        check_language(table.expression_language)
        self.decision_table = table
        self.output_path = output_path
        self.cancelled = cancelled
        self.dependencies = tuple((dependencies or {}).items())
        self.required_inputs = frozenset(required_inputs)
        self.inputs = {}
        for col in table.inputs:
            check_language(col.expression_language)
            if not _name(col.expression) or col.input_values is not None:
                raise ValueError("Expected a declared FEEL input name without an allowed-values list")
            if col.expression in self.inputs and self.inputs[col.expression] != col.typeRef:
                raise ValueError("Conflicting types for the same input")
            self.inputs[col.expression] = col.typeRef
        names = tuple(col.name for col in table.outputs)
        if len(names) > 1 and (not all(map(_name, names)) or len(set(names)) != len(names)):
            raise ValueError("Each compound output needs a distinct simple name")
        for col in table.outputs:
            if col.output_values is not None or col.default_output_entry is not None:
                raise ValueError("Output ranks and defaults are outside this FEEL subset")
        if any(col.typeRef and col.typeRef not in _TYPES for col in (*table.inputs, *table.outputs)):
            raise ValueError("Unsupported decision column type")

        self.rows = []
        for row in table.rules:
            try:
                for cell in (*row.inputEntries, *row.outputEntries):
                    check_language(cell.expression_language)
                tests = [(cell.input.expression, _unary(cell.text, self.inputs)) for cell in row.inputEntries]
                outputs = [(cell.output.name, cell.output.typeRef, _operand(cell.text, self.inputs)) for cell in row.outputEntries]
            except ValueError as exc:
                raise ValueError(f"Decision {table.decision_id!r}, rule {row.id!r}: {exc}") from exc
            self.rows.append((row.id, tests, outputs))

    def evaluate(self, data):
        """Evaluate each reachable decision once, with only its direct dependencies in scope."""
        deadline = monotonic() + 1
        if not self.dependencies:
            return self._evaluate(data, deadline, {}, 65536)[0]
        completed, sizes = {}, {}
        remaining = 65536

        def visit(decision):
            nonlocal remaining
            if decision not in completed:
                dependencies = {name: visit(child).value for name, child in decision.dependencies}
                scope = ChainMap(dependencies, data) if dependencies else data
                result, size = decision._evaluate(scope, deadline, sizes, remaining)
                completed[decision] = result
                sizes[id(result.value)] = size
                remaining -= size
            return completed[decision]

        return visit(self)

    def _evaluate(self, data, deadline, sizes, remaining):
        def typed(value, kind):
            # Only a list produced by a bound decision in this call can enter the scalar evaluator.
            if not kind and type(value) is list and id(value) in sizes:
                return value
            return _scalar(value, kind)

        def check_running():
            if (self.cancelled is not None and self.cancelled()) or monotonic() >= deadline:
                raise ValueError("Decision cancelled or time limit exceeded")

        for name in self.required_inputs:
            if name not in data:
                raise ValueError(f'Decision {self.decision_table.decision_id!r}: missing required input {name!r}')
        if any(name not in data for name in self.inputs):
            raise ValueError("Missing declared decision input")
        inputs = {name: typed(data[name], kind) for name, kind in self.inputs.items()}
        values, rule_ids = [], []
        size = 0
        for rule_id, tests, outputs in self.rows:
            check_running()
            if all(test(inputs[name], inputs) for name, test in tests):
                row = {}
                for name, kind, operand in outputs:
                    value = typed(operand(inputs), kind)
                    size += 1 + (len(name) if len(outputs) > 1 else 0)
                    if type(value) is list:
                        size += sizes[id(value)]
                    else:
                        size += len(value) if type(value) is str else 1
                    if size > remaining:
                        raise ValueError("Decision result exceeds the size limit")
                    row[name] = value
                values.append(row if len(outputs) > 1 else row[outputs[0][0]])
                rule_ids.append(rule_id)
        check_running()
        return DecisionResult(values, tuple(rule_ids)), size
