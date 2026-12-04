# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache

from ..parser.BpmnDmnParser import BpmnDmnParser


def _read_model(xml, filename):
    return BpmnDmnParser().add_dmn_str(xml, filename)


# A model may occur in both the root and a subprocess. Discard parsed trees after this restore.
_model_reader = ContextVar('dmn_model_reader', default=_read_model)


@contextmanager
def model_restore():
    token = _model_reader.set(lru_cache(maxsize=None)(_read_model))
    try:
        yield
    finally:
        _model_reader.reset(token)


def restore_models(records):
    read = _model_reader.get()
    return {ref: read(record['xml'], record.get('filename')) for ref, record in records.items()}
