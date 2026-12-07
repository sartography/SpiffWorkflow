# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

"""Bounded FEEL built-ins and the DMN 1.6 business dialect defaults."""

import logging
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, DecimalException

from .feel_values import Months, _duration_text, arithmetic, duration, feel_date, feel_datetime, feel_time, fixed_offset


_ZERO = Decimal(0)
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_WEEKDAYS = ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday')
_MONTH_NAMES = ('January', 'February', 'March', 'April', 'May', 'June', 'July', 'August',
                'September', 'October', 'November', 'December')
_NUMERIC_TEXT = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?')
_WARNED = ContextVar('bfeel_warnings', default=None)
_LOG = logging.getLogger('spiff.dmn')


@contextmanager
def warning_scope():
    """Report a given dialect default once per decision evaluation, including its dependencies."""
    token = _WARNED.set(set())
    try:
        yield
    finally:
        _WARNED.reset(token)


def default_value(operation, value):
    seen = _WARNED.get()
    if seen is not None and operation not in seen:
        seen.add(operation)
        _LOG.warning('B-FEEL used its default for %s', operation)
    return value


def _date(*args):
    if len(args) == 1:
        return feel_date(args[0])
    if all(type(n) is Decimal and n == n.to_integral_value() and 1 <= n <= 9999 for n in args):
        try:
            return date(*(int(n) for n in args))
        except ValueError:
            pass
    return None


def _time(*args):
    if len(args) == 1:
        return feel_time(args[0])
    hour, minute, second = args[:3]
    if not all(type(n) is Decimal for n in (hour, minute, second)):
        return None
    if not (0 <= hour < 24 and 0 <= minute < 60 and 0 <= second < 60):
        return None
    if hour != int(hour) or minute != int(minute) or second != second.quantize(Decimal('.000001')):
        return None
    offset = args[3] if len(args) == 4 else None
    if offset is not None and (type(offset) is not timedelta or abs(offset) > timedelta(hours=14)
                               or offset % timedelta(minutes=1)):
        return None
    return time(int(hour), int(minute), int(second), int((second % 1) * 1000000),
                timezone(offset) if offset is not None else None)


def _date_and_time(*args):
    if len(args) == 1:
        return feel_datetime(args[0])
    day, clock = args[:2]
    if type(day) not in (date, datetime) or type(clock) is not time:
        return None
    if len(args) == 3:
        offset = fixed_offset(args[2])
        if clock.tzinfo is not None or offset is None:
            return None
        clock = clock.replace(tzinfo=offset)
    return datetime.combine(day, clock)


def _number(value):
    if type(value) is Decimal:
        return value
    if type(value) is str and _NUMERIC_TEXT.fullmatch(value):
        try:
            return +Decimal(value)
        except DecimalException:
            pass
    return None


def _string(value):
    if type(value) is str:
        return value
    if type(value) is bool:
        return 'true' if value else 'false'
    if type(value) is Decimal:
        if value.adjusted() > 255 or value.as_tuple().exponent < -255:
            raise ValueError('FEEL string exceeds the size limit')
        text = format(value, 'f')
        result = text.rstrip('0').rstrip('.') if '.' in text else text
        if len(result) > 256:
            raise ValueError('FEEL string exceeds the size limit')
        return result
    if type(value) in (date, time, datetime):
        return value.isoformat()
    if type(value) in (Months, timedelta):
        return _duration_text(value)
    return None


def _calendar(name, value):
    if type(value) not in (date, datetime):
        return None
    if name == 'day of week':
        return _WEEKDAYS[value.weekday()]
    if name == 'month of year':
        return _MONTH_NAMES[value.month - 1]
    if name == 'week of year':
        return Decimal(value.isocalendar().week)
    return Decimal(value.toordinal() - date(value.year, 1, 1).toordinal() + 1)


# The parser rejects other names and arities before evaluation.
ARITIES = {'date': (1, 3), 'time': (1, 3, 4), 'date and time': (1, 2, 3), 'duration': (1,),
           'day of week': (1,), 'month of year': (1,), 'day of year': (1,), 'week of year': (1,),
           'not': (1,), 'sum': (1,), 'count': (1,), 'number': (1,), 'string': (1,)}
_DEFAULTS = {'date': _EPOCH.date(), 'time': _EPOCH.timetz(), 'date and time': _EPOCH, 'duration': Months(0),
             'day of week': '', 'month of year': '', 'day of year': _ZERO, 'week of year': _ZERO,
             'not': False, 'sum': _ZERO, 'count': _ZERO, 'number': _ZERO, 'string': ''}
_CONVERSIONS = {'date': _date, 'time': _time, 'date and time': _date_and_time, 'duration': duration,
                'number': _number, 'string': _string}


def sum_values(values, spend, bfeel):
    """Sum numeric items with the caller's budget and the selected dialect's list rules."""
    total = None
    invalid = False
    for item in values:
        spend()
        if type(item) is not Decimal:
            invalid |= not bfeel
            if bfeel:
                default_value('sum', None)
        elif not invalid:
            try:
                total = item if total is None else total + item
            except DecimalException:
                invalid = True
    if invalid:
        return _ZERO if bfeel else None
    return _ZERO if bfeel and total is None else total


def builtin(name, args, spend, bfeel):
    """Apply a supported built-in. Only expression-domain errors receive a default."""
    first = args[0]
    if name in _CONVERSIONS:
        result = _CONVERSIONS[name](*args)
    elif name == 'not':
        result = not first if type(first) is bool else None
    elif name == 'sum':
        result = sum_values(first if type(first) is list else [first], spend, bfeel)
    elif name == 'count':
        result = Decimal(len(first) if type(first) is list else 1)
    else:
        result = _calendar(name, first)
    return default_value(name, _DEFAULTS[name]) if bfeel and result is None else result


def bfeel_arithmetic(op, left, right):
    """Apply the operand conversions in DMN 1.6 sections 11.9 and 11.10."""
    kinds = (type(left), type(right))
    if op in ('+', '-') and str in kinds:
        if op == '-':
            return ''
        return arithmetic('+', _string(left) or '', _string(right) or '')
    duration_types = (Months, timedelta)
    if op in ('*', '/') and (kinds[0] in duration_types or kinds[1] in duration_types):
        if kinds[0] not in duration_types and op == '*':
            left, right = right, left
        if type(left) in duration_types and type(right) not in duration_types:
            factor = _number(right)
            zero_duration = Months(0) if type(left) is Months else timedelta(0)
            result = arithmetic(op, left, factor if factor is not None else _ZERO)
            return default_value(op, zero_duration) if result is None else result
    if Decimal in kinds:
        left, right = _number(left), _number(right)
        result = arithmetic(op, _ZERO if left is None else left, _ZERO if right is None else right)
        return default_value(op, _ZERO) if result is None else result
    if op in ('+', '-') and kinds[0] in (date, datetime, time, *duration_types) and (right is None or type(right) is bool):
        return default_value(op, left)
    if op == '+' and kinds[1] in (date, datetime, time, *duration_types) and (left is None or type(left) is bool):
        return default_value(op, right)
    return arithmetic(op, left, right)
