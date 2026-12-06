# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Values used by the bounded FEEL evaluator and its JSON boundary."""

import calendar
import operator
import re
from collections import ChainMap
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Context, Decimal, DecimalException, ROUND_HALF_EVEN
from typing import NamedTuple


DECIMAL128 = Context(prec=34, rounding=ROUND_HALF_EVEN, Emin=-6143, Emax=6144, clamp=1)
MAX_INTEGER = 2**53 - 1
_COMPARISONS = {'<': operator.lt, '<=': operator.le, '>': operator.gt, '>=': operator.ge}
_ARITHMETIC = {'+': operator.add, '-': operator.sub, '*': operator.mul, '/': operator.truediv}
_MONTHS = re.compile(r'(-)?P(?:(\d+)Y)?(?:(\d+)M)?')
_DAYS = re.compile(r'(-)?P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)(?:\.(\d{1,6}))?S)?)?')


class Months(NamedTuple):
    count: int


class Interval(NamedTuple):
    low: object
    high: object
    closed_low: bool
    closed_high: bool


@dataclass(frozen=True, eq=False)
class Function:
    parameters: tuple
    body: tuple
    scope: dict

    def bind(self, arguments, names, evaluate_argument):
        if len(arguments) != len(self.parameters):
            raise ValueError(f'Expected {len(self.parameters)} FEEL function arguments, got {len(arguments)}')
        if names is not None:
            by_name = dict(zip(names, arguments))
            if by_name.keys() != {name for name, _ in self.parameters}:
                raise ValueError('FEEL argument names must match the formal parameters')
            arguments = [by_name[name] for name, _ in self.parameters]
        local = {}
        for (name, kind), argument in zip(self.parameters, arguments):
            local[name] = check_type(evaluate_argument(argument), kind)
        return ChainMap(local, self.scope)


TYPES = {'number': Decimal, 'boolean': bool, 'string': str, 'date': date,
         'days and time duration': timedelta, 'years and months duration': Months, 'list': list, 'context': dict,
         'function': Function}
_TYPE_NAMES = {kind: name for name, kind in TYPES.items()} | {type(None): 'null', Interval: 'range'}


def feel_date(value):
    if type(value) is date:
        return value
    if type(value) is str and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    return None


def duration(value):
    if type(value) is not str:
        return None
    match = _MONTHS.fullmatch(value)
    if match and any(match.groups()[1:]):
        sign, years, months = match.groups()
        return Months((-1 if sign else 1) * (int(years or 0) * 12 + int(months or 0)))
    match = _DAYS.fullmatch(value)
    if match and any(match.groups()[1:]) and not value.endswith('T'):
        sign, days, hours, minutes, seconds, fraction = match.groups()
        try:
            val = timedelta(days=int(days or 0), hours=int(hours or 0), minutes=int(minutes or 0),
                            seconds=int(seconds or 0), microseconds=int((fraction or '0').ljust(6, '0')))
            return -val if sign else val
        except OverflowError:
            pass
    return None


def _duration_text(value):
    if type(value) is Months:
        years, months = divmod(abs(value.count), 12)
        text = f'{years}Y' if years else ''
        if months or not years:
            text += f'{months}M'
        return ('-P' if value.count < 0 else 'P') + text
    negative = value < timedelta(0)
    # Use the signed microsecond count. Negating timedelta.max can overflow.
    micros = abs((value.days * 86400 + value.seconds) * 1000000 + value.microseconds)
    days, micros = divmod(micros, 86400 * 1000000)
    hours, micros = divmod(micros, 3600 * 1000000)
    minutes, micros = divmod(micros, 60 * 1000000)
    seconds, fraction = divmod(micros, 1000000)
    text = (f'{hours}H' if hours else '') + (f'{minutes}M' if minutes else '')
    if seconds or fraction or not (days or text):
        text += str(seconds) + (f'.{fraction:06d}'.rstrip('0') if fraction else '') + 'S'
    return ('-' if negative else '') + 'P' + (f'{days}D' if days else '') + ('T' + text if text else '')


class RecordType(NamedTuple):
    name: str
    fields: tuple


def check_type(value, kind):
    if value is None or not kind or kind == 'Any':
        return value
    if isinstance(kind, RecordType):
        if type(value) is not dict:
            raise ValueError(f'Expected a context for {kind.name!r}')
        for field, field_type in kind.fields:
            if field not in value:
                raise ValueError(f'Missing field {field!r} of {kind.name!r}')
            check_type(value[field], field_type)
    elif type(value) is not TYPES[kind]:
        raise ValueError('Unsupported FEEL value or type')
    return value


def read_value(value, spend, depth=0):
    """Copy only bounded, plain data into the expression scope."""
    spend()
    if depth > 32:
        raise ValueError('FEEL input exceeds the nesting limit')
    kind = type(value)
    if value is None or kind is bool:
        return value
    if kind is str:
        if len(value) > 256:
            raise ValueError('FEEL value exceeds the size limit')
        return value
    if kind in (int, float, Decimal):
        if kind is int and value.bit_length() > 53:
            raise ValueError('FEEL integer exceeds the size limit')
        number = Decimal(str(value)) if kind is float else Decimal(value)
        if not number.is_finite():
            raise ValueError('Expected a finite FEEL number')
        try:
            return +number
        except DecimalException as exc:
            raise ValueError('FEEL number exceeds decimal128') from exc
    if kind is dict:
        result = {}
        for key, item in value.items():
            if type(key) is not str or len(key) > 256:
                raise ValueError('Expected a bounded FEEL context key')
            result[key] = read_value(item, spend, depth + 1)
        return result
    if kind is list:
        return [read_value(item, spend, depth + 1) for item in value]
    if kind in (date, timedelta, Months):
        return value
    raise ValueError('Unsupported FEEL value or type')


def json_value(value, spend, depth=0, *, typed=False):
    """Deliver interoperable workflow values after all dependent decisions finish."""
    spend()
    if depth > 128:
        raise ValueError('FEEL result exceeds the nesting limit')
    kind = type(value)
    if kind is Decimal:
        if typed:
            value = str(value)
        elif value == value.to_integral_value():
            if abs(value) <= MAX_INTEGER:
                return int(value)
            raise ValueError('FEEL integer exceeds the safe JSON integer range for exact precision')
        else:
            number = float(value)
            if Decimal(str(number)) == value:
                return number
            raise ValueError('FEEL number cannot be written to JSON without precision loss')
    elif kind is list:
        value = [json_value(item, spend, depth + 1, typed=typed) for item in value]
    elif kind is dict:
        value = {key: json_value(item, spend, depth + 1, typed=typed) for key, item in value.items()}
    elif kind is date:
        value = value.isoformat()
    elif kind in (Months, timedelta):
        value = _duration_text(value)
    elif kind is Interval:
        if not typed:
            raise ValueError('A FEEL range cannot be written to JSON')
        value = {'low': json_value(value.low, spend, depth + 1, typed=True),
                 'high': json_value(value.high, spend, depth + 1, typed=True),
                 'closed_low': value.closed_low, 'closed_high': value.closed_high}
    elif kind is Function:
        raise ValueError('A FEEL function cannot be written to JSON')
    return {'type': _TYPE_NAMES[kind], 'value': value} if typed else value


def equal(left, right, spend):
    spend()
    if type(left) is not type(right):
        return False if left is None or right is None else None
    if type(left) is list:
        return len(left) == len(right) and all(equal(a, b, spend) is True for a, b in zip(left, right))
    if type(left) is dict:
        return len(left) == len(right) and all(k in right and equal(v, right[k], spend) is True for k, v in left.items())
    if type(left) is Interval:
        return (left.closed_low == right.closed_low and left.closed_high == right.closed_high and
                equal(left.low, right.low, spend) is True and equal(left.high, right.high, spend) is True)
    return left == right


def compare(op, left, right):
    if type(left) is type(right) and type(left) in (Decimal, str, date, timedelta, Months):
        return _COMPARISONS[op](left, right)
    return None


def contains(container, value, spend):
    if type(container) is Interval:
        lower = compare('<=' if container.closed_low else '<', container.low, value)
        upper = compare('<=' if container.closed_high else '<', value, container.high)
        return logic('and', lower, upper)
    if type(container) is list:
        return any(equal(value, item, spend) is True for item in container)
    return equal(value, container, spend)


def logic(op, left, right):
    decisive = op == 'or'
    if left is decisive or right is decisive:
        return decisive
    return not decisive if type(left) is bool and type(right) is bool else None


def arithmetic(op, left, right):
    if op == '+' and (type(left) is str or type(right) is str):
        if type(left) is not str or type(right) is not str:
            raise ValueError('FEEL string concatenation requires two strings')
        if len(left) + len(right) > 256:
            raise ValueError('FEEL string exceeds the size limit')
        return left + right
    try:
        if type(left) is Decimal and type(right) is Decimal:
            return _ARITHMETIC[op](left, right)
        if op not in ('+', '-'):
            return None
        if op == '+' and type(right) is date and type(left) in (Months, timedelta):
            left, right = right, left
        if type(left) is date and type(right) is Months:
            offset = right.count if op == '+' else -right.count
            year, month = divmod(left.year * 12 + left.month - 1 + offset, 12)
            return date(year, month + 1, min(left.day, calendar.monthrange(year, month + 1)[1]))
        if type(left) is Months and type(right) is Months:
            return Months(_ARITHMETIC[op](left.count, right.count))
        if type(left) is date and type(right) is timedelta:
            # Start at midnight, then take the date of the signed result.
            return left + (right if op == '+' else -right)
        if ((type(left) is timedelta and type(right) is timedelta) or
                (op == '-' and type(left) is date and type(right) is date)):
            return _ARITHMETIC[op](left, right)
    except (DecimalException, ValueError, OverflowError):
        pass
    return None
