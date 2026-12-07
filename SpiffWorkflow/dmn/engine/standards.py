# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Bounded FEEL evaluation for host-approved decisions."""

from decimal import Decimal, localcontext
from operator import itemgetter
from time import monotonic
from typing import TYPE_CHECKING, NamedTuple

from . import feel
from .feel_builtins import sum_values, warning_scope
from .feel_values import (DECIMAL128, TYPES, Interval, RecordType, check_type, duration, equal, feel_date,
                          feel_datetime, feel_time, json_value, read_value)

if TYPE_CHECKING:
    from ..specs.model import DmnSource

_WORK_LIMIT = 262144
_TEMPORAL_INPUTS = {'date': feel_date, 'time': feel_time, 'date and time': feel_datetime,
                    'days and time duration': duration, 'years and months duration': duration}


class BoxedExpression(NamedTuple):
    decision_id: str
    model_namespace: str
    source: 'DmnSource'
    source_digest: str
    expression: tuple
    expression_language: str | None = None


class DecisionResult(NamedTuple):
    value: bool | int | float | str | dict | list | None
    rule_ids: tuple


def _name(text):
    return isinstance(text, str) and feel.NAME.fullmatch(text) and text not in feel.CONSTANTS


def _collect_extreme(values, aggregation, spend):
    op = '<' if aggregation == 'MIN' else '>'
    best = None
    has_null = False
    for value in values:
        if value is None:
            has_null = True
            continue
        if best is None:
            best = value
        better = feel.relation(op, value, best, spend)
        if better is None:
            raise ValueError(f"COLLECT {aggregation} requires comparable outputs of the same FEEL type")
        if better:
            best = value
    return None if has_null else best


class _Budget:
    def __init__(self, cancelled):
        self.cancelled = cancelled
        self.deadline = monotonic() + 1
        self.remaining = _WORK_LIMIT

    def check(self):
        if (self.cancelled is not None and self.cancelled()) or monotonic() >= self.deadline:
            raise ValueError("Decision cancelled or time limit exceeded")

    def spend(self):
        self.remaining -= 1
        if self.remaining < 0:
            raise ValueError("FEEL work limit exceeded")
        if self.remaining % 64 == 0:
            self.check()


class StandardsDecision:
    """A compiled decision and its trusted workflow destination. Create with bind_dmn()."""

    hit_policies = ('FIRST', 'UNIQUE', 'COLLECT', 'PRIORITY', 'ANY', 'RULE ORDER', 'OUTPUT ORDER')
    collect_aggregations = ('SUM', 'COUNT', 'MIN', 'MAX')
    expression_language = 'FEEL'
    expression_languages = ('FEEL', 'B-FEEL')

    def __init__(self, table, output_path, cancelled=None, *, dependencies=None, required_inputs=None,
                 functions=None, result_format='json', input_arguments=None, scope_names=()):
        if not isinstance(output_path, tuple) or not 1 <= len(output_path) <= 16 or not all(map(_name, output_path)):
            raise ValueError("The decision needs a tuple of simple workflow keys")
        if result_format not in ('json', 'typed'):
            raise ValueError(f'Unsupported DMN result format {result_format!r}')
        self.definition = table
        self.output_path = output_path
        self.result_format = result_format
        self.cancelled = cancelled
        self.input_arguments = input_arguments or {}
        self.model_graph = None
        self.dependencies = tuple((dependencies or {}).items())
        self.functions = functions or {}
        self.required_inputs = required_inputs or {}
        bfeel = feel.check_language(table.expression_language)
        self.expression_language = 'B-FEEL' if bfeel else 'FEEL'

        def dialect(declaration):
            return bfeel if declaration is None else feel.check_language(declaration)

        if isinstance(table, BoxedExpression):
            return
        self.decision_table = table
        if table.hit_policy not in self.hit_policies or (table.aggregation is not None and
                (table.hit_policy != 'COLLECT' or table.aggregation not in self.collect_aggregations)):
            policy = ' '.join(filter(None, (table.hit_policy, table.aggregation)))
            raise ValueError(f"Decision {table.decision_id!r}: unsupported standards hit policy {policy}")
        if table.aggregation and len(table.outputs) != 1:
            raise ValueError(f"Decision {table.decision_id!r}: COLLECT {table.aggregation} requires one output column")
        width = len(table.inputs) + len(table.outputs)
        if not table.outputs or width > 32 or len(table.rules) > 1024 or width * len(table.rules) > 16384:
            raise ValueError("Decision table exceeds the supported dimensions")

        # Older, standalone tables declare their inputs through simple input columns.
        self.required_inputs = (required_inputs if required_inputs is not None else
                                {col.expression: col.typeRef for col in table.inputs
                                 if _name(col.expression) and col.expression not in self.functions})
        scope = self.required_inputs.keys() | (dependencies or {}).keys() | self.functions.keys() | set(scope_names)
        if any(col.typeRef and col.typeRef not in TYPES for col in (*table.inputs, *table.outputs)):
            raise ValueError("Unsupported decision column type")
        self.inputs = {}
        self.input_keys = {}
        first_dialects = {}
        self.input_values = []
        for col in table.inputs:
            language = dialect(col.expression_language)
            # Reuse identical input expressions only when they also use the same language.
            key = col.expression if first_dialects.setdefault(col.expression, language) == language else (col.expression, language)
            self.input_keys[col.id] = key
            values_bfeel = dialect(col.values_language)
            if col.input_values is not None:
                self.input_values.append((key, feel.unary_tests(col.input_values, scope, bfeel=values_bfeel)))
            if key in self.inputs and self.inputs[key][1] != col.typeRef:
                raise ValueError("Conflicting types for the same input")
            try:
                self.inputs[key] = (feel.expression(col.expression, scope, bfeel=language), col.typeRef)
            except ValueError as exc:
                raise ValueError(f"Decision {table.decision_id!r}: {exc}") from exc
        names = tuple(col.name for col in table.outputs)
        if len(names) > 1 and (len(set(names)) != len(names) or
                               any(not isinstance(name, str) or not name.strip() or len(name) > 256 for name in names)):
            raise ValueError("Each compound output needs a distinct, nonempty name of up to 256 characters")
        self.output_values = {}
        defaults = []
        for col in table.outputs:
            values_bfeel = dialect(col.values_language)
            default_bfeel = dialect(col.default_language)
            if col.output_values is not None:
                tests = feel.unary_tests(col.output_values, scope, bfeel=values_bfeel)
                if tests:
                    self.output_values[col.name] = tests
            if col.default_output_entry is not None:
                defaults.append((col.name, col.typeRef, feel.expression(col.default_output_entry, scope, bfeel=default_bfeel)))
        if table.hit_policy in ('PRIORITY', 'OUTPUT ORDER') and not self.output_values:
            raise ValueError(f"{table.hit_policy} needs a ranked output column")
        self.defaults = defaults if len(defaults) == len(table.outputs) else None

        self.rows = []
        for row in table.rules:
            tests, outputs = [], []
            try:
                for cell in row.inputEntries:
                    unary = feel.unary_tests(cell.text, scope, bfeel=dialect(cell.expression_language))
                    tests.append((self.input_keys[cell.input.id], unary))
                for cell in row.outputEntries:
                    operand = feel.expression(cell.text, scope, bfeel=dialect(cell.expression_language))
                    outputs.append((cell.output.name, cell.output.typeRef, operand))
            except ValueError as exc:
                raise ValueError(f"Decision {table.decision_id!r}, rule {row.id!r}: {exc}") from exc
            self.rows.append((row.id, tests, outputs))

    def evaluate(self, data):
        """Evaluate each reachable decision once, with only its direct dependencies in scope."""
        budget = _Budget(self.cancelled)
        completed, sizes = {}, {}
        remaining = 65536

        def visit(decision):
            nonlocal remaining
            if decision not in completed:
                scope = decision.functions.copy()
                scope.update((name, visit(child).value) for name, child in decision.dependencies)
                result, size = decision._evaluate(data, scope, budget.spend, budget.check, sizes, remaining)
                completed[decision] = result
                sizes[id(result.value)] = size
                remaining -= size
            return completed[decision]

        with localcontext(DECIMAL128), warning_scope():
            result = visit(self)
            value = json_value(result.value, budget.spend, typed=self.result_format == 'typed')
            budget.check()
            return DecisionResult(value, result.rule_ids)

    def evaluate_box(self, scope, spend):
        # The enclosing expression owns the deadline and work counter.
        result, _ = self._evaluate({}, scope, spend, spend, {}, 65536)
        return result.value

    def _evaluate(self, data, scope, spend, check, sizes, remaining):
        check()
        for name, kind in self.required_inputs.items():
            argument = self.input_arguments.get(name, name)
            if argument not in data:
                raise ValueError(f'Decision {self.definition.decision_id!r}: missing required input {name!r}')
            value = read_value(data[argument], spend)
            if type(value) is str and kind in _TEMPORAL_INPUTS:
                value = _TEMPORAL_INPUTS[kind](value)
                if value is None:
                    raise ValueError(f'Invalid {kind} input {name!r}')
            scope[name] = check_type(value, kind) if isinstance(kind, RecordType) or kind in TYPES else value
        size = 0

        def charge(value, depth=0):
            nonlocal size
            spend()
            if depth > 128:
                raise ValueError('FEEL result exceeds the nesting limit')
            kind = type(value)
            if kind in (dict, list) and id(value) in sizes:
                size += sizes[id(value)]
            elif kind is list:
                size += len(value)
                for item in value:
                    charge(item, depth + 1)
            elif kind is dict:
                for key, item in value.items():
                    size += 1 + len(key)
                    charge(item, depth + 1)
            elif kind is Interval:
                charge(value.low, depth + 1)
                charge(value.high, depth + 1)
            else:
                size += len(value) if kind is str else 1
            if size > remaining:
                raise ValueError("Decision result exceeds the size limit")

        if isinstance(self.definition, BoxedExpression):
            value = feel.evaluate(self.definition.expression, scope, spend)
            charge(value)
            return DecisionResult(value, ()), size

        columns = {text: check_type(feel.evaluate(node, scope, spend), kind)
                   for text, (node, kind) in self.inputs.items()}
        for name, allowed in self.input_values:
            if not feel.matches(columns[name], allowed, scope, spend):
                raise ValueError(f"Decision {self.definition.decision_id!r}: input {name!r} is outside its allowed values")

        def keep(value):
            nonlocal size
            if len(self.decision_table.outputs) == 1:
                size += 1
            charge(value)
            return value

        def output_value(outputs):
            row = {name: check_type(feel.evaluate(operand, scope, spend), kind)
                   for name, kind, operand in outputs}
            ranks = []
            for name, allowed in self.output_values.items():
                rank = next((i for i, test in enumerate(allowed)
                             if feel.matches(row[name], (test,), scope, spend)), None)
                if rank is None:
                    raise ValueError(f"Decision {self.decision_table.decision_id!r}: "
                                     f"output {name!r} is outside its allowed values")
                ranks.append(rank)
            return (row if len(outputs) > 1 else row[outputs[0][0]]), ranks

        policy = self.decision_table.hit_policy
        matched = []
        for rule_id, tests, outputs in self.rows:
            check()
            if not all(feel.matches(columns[name], test, scope, spend) for name, test in tests):
                continue
            if policy == 'UNIQUE' and matched:
                raise ValueError(f"Decision {self.decision_table.decision_id!r}: UNIQUE rules "
                                 f"{matched[0][0]!r} and {rule_id!r} both match")
            matched.append((rule_id, outputs))
            if policy == 'FIRST':
                break

        if not matched:
            result = keep(output_value(self.defaults)[0]) if self.defaults is not None else None
        elif policy == 'OUTPUT ORDER':
            ranked = []
            for _, outputs in matched:
                value, ranks = output_value(outputs)
                ranked.append((ranks, keep(value)))
            ranked.sort(key=itemgetter(0))
            result = [value for _, value in ranked]
        elif policy in ('RULE ORDER', 'COLLECT'):
            values = (output_value(outputs)[0] for _, outputs in matched)
            aggregation = self.decision_table.aggregation
            if aggregation == 'SUM':
                result = keep(sum_values(values, spend, self.expression_language == 'B-FEEL'))
            elif aggregation == 'COUNT':
                result = keep(Decimal(sum(1 for _ in values)))
            elif aggregation in ('MIN', 'MAX'):
                result = keep(_collect_extreme(values, aggregation, spend))
            else:
                result = [keep(value) for value in values]
        else:
            result, best = output_value(matched[0][1])
            for rule_id, outputs in matched[1:]:
                other, ranks = output_value(outputs)
                if policy == 'ANY' and equal(result, other, spend) is not True:
                    raise ValueError(f"Decision {self.decision_table.decision_id!r}: ANY rules "
                                     f"{matched[0][0]!r} and {rule_id!r} must have the same output")
                if policy == 'PRIORITY' and ranks < best:
                    result, best = other, ranks
            keep(result)
        check()
        return DecisionResult(result, tuple(rule_id for rule_id, _ in matched)), size


class DecisionService(StandardsDecision):
    """A service exposes the declared output decisions and checks its declared arguments."""

    def __init__(self, *args, output_types, **kwargs):
        super().__init__(*args, **kwargs)
        self.output_types = output_types

    def invoke(self, inputs):
        if not isinstance(inputs, dict) or inputs.keys() != self.required_inputs.keys():
            raise ValueError(f'Service {self.definition.decision_id!r} requires inputs {list(self.required_inputs)!r}')
        return self.evaluate(inputs).value

    def evaluate(self, data):
        for name, kind in self.required_inputs.items():
            if name not in data or (data[name] is None and kind not in (None, 'Any')):
                raise ValueError(f'Service {self.definition.decision_id!r}: missing required input {name!r}')
        result = super().evaluate(data)
        outputs = result.value['value'] if self.result_format == 'typed' else result.value
        return DecisionResult(outputs, result.rule_ids)
