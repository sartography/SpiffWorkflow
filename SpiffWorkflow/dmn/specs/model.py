# Copyright (C) 2023, 2026 Sartography
#
# This file is part of SpiffWorkflow.
#
# SpiffWorkflow is free software; you can redistribute it and/or
# modify it under the terms of the GNU Lesser General Public
# License as published by the Free Software Foundation; either
# version 3.0 of the License, or (at your option) any later version.
#
# SpiffWorkflow is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
# Lesser General Public License for more details.
#
# You should have received a copy of the GNU Lesser General Public
# License along with this library; if not, write to the Free Software
# Foundation, Inc., 51 Franklin Street, Fifth Floor, Boston, MA
# 02110-1301  USA

from __future__ import annotations

from collections import OrderedDict
from functools import cached_property
from hashlib import sha256
from dataclasses import InitVar, dataclass, field
from enum import Enum
from typing import NamedTuple

from ...util.deep_merge import DeepMerge


class HitPolicy(Enum):
    UNIQUE = "UNIQUE"
    COLLECT = "COLLECT"
    # ANY = "ANY"
    # PRIORITY = "PRIORITY"
    # FIRST = "FIRST"
    # OUTPUT_ORDER = "OUTPUT ORDER"
    # RULE_ORDER = "RULE ORDER"

# class Aggregation(Enum):
    # SUM = "SUM"
    # COUNT = "COUNT"
    # MIN = "MIN"
    # MAX = "MAX"

class Decision:
    def __init__(self, id, name):
        self.id = id
        self.name = name

        self.decisionTables = []


class Input(NamedTuple):
    id: str
    label: str
    name: str
    expression: str | None
    typeRef: str | None
    input_values: str | None = None
    expression_language: str | None = None
    values_language: str | None = None
    description: str = ''


class Output(NamedTuple):
    id: str
    label: str
    name: str
    typeRef: str
    output_values: str | None = None
    default_output_entry: str | None = None
    values_language: str | None = None
    default_language: str | None = None
    description: str = ''


class InputEntry(NamedTuple):
    id: str
    input: Input
    description: str = ''
    lhs: tuple[str | None, ...] = ()
    text: str | None = None
    expression_language: str | None = None


class OutputEntry(NamedTuple):
    id: str
    output: Output
    description: str = ''
    text: str | None = ''
    expression_language: str | None = None


class Rule(NamedTuple):
    id: str
    row_number: int = 0
    description: str = ''
    inputEntries: tuple[InputEntry, ...] = ()
    outputEntries: tuple[OutputEntry, ...] = ()
    annotations: tuple[str | None, ...] = ()

    def output_as_dict(self, task):
        script_engine = task.workflow.script_engine
        out = OrderedDict()
        for outputEntry in self.outputEntries:
            # try to use the id, but fall back to label if no name is provided.
            key = outputEntry.output.name or outputEntry.output.label
            if hasattr(outputEntry, "text") and outputEntry.text:
                outvalue = script_engine.evaluate(task, outputEntry.text)
            else:
                outvalue = ""
            if '.' in key:         # we need to allow for dot notation in the DMN -
                                   # I would use box to do this, but they didn't have a feature to build
                                   # a dict based on a dot notation withoug eval
                                   # so we build up a dictionary structure based on the key, and let the parent
                                   # do a deep merge
                currentout = {}
                subkeylist = list(reversed(key.split('.')))
                for subkey in subkeylist[:-1]:
                    currentout[subkey] = outvalue
                    outvalue = currentout
                    currentout = {}
                basekey = subkeylist[-1]
                out[basekey] = DeepMerge.merge(out.get(basekey,{}),outvalue)
            else:
                out[key] = outvalue
        return out


@dataclass(frozen=True)
class DmnSource:
    xml: str
    filename: str | None = None

    @cached_property
    def ref(self):
        # The logical filename can qualify a reference within this document.
        return sha256(((self.filename or '') + '\0' + self.xml).encode()).hexdigest()


@dataclass(frozen=True)
class DecisionTable:
    """The ordered definition used by both XML imports and restored workflows.

    Values and defaults retain their source expression text. The digest identifies
    the UTF-8 serialization of the imported XML root. A legacy snapshot has no digest.
    """
    id: str
    name: str
    hit_policy: str
    inputs: tuple[Input, ...] = ()
    outputs: tuple[Output, ...] = ()
    rules: tuple[Rule, ...] = ()
    decision_id: str | None = None
    decision_name: str | None = None
    model_namespace: str | None = None
    source_digest: str | None = None
    expression_language: str | None = None
    aggregation: str | None = None
    description: str = ''
    annotations: tuple[str | None, ...] = ()
    source: DmnSource | None = field(default=None, compare=False, repr=False)
    legacy_snapshot: InitVar[bool] = False

    def __post_init__(self, legacy_snapshot):
        seen = set()

        def check_id(value, location):
            if not isinstance(value, str) or not value or value in seen:
                raise ValueError(f"{location}: missing or duplicate ID {value!r}")
            seen.add(value)

        location = f"Decision {self.decision_id or self.id!r}"
        check_id(self.id, location)
        for column in (*self.inputs, *self.outputs):
            check_id(column.id, location)
        input_columns = frozenset(self.inputs)
        output_columns = frozenset(self.outputs)
        for rule in self.rules:
            row = f"{location}, row {rule.id!r}"
            check_id(rule.id, row)
            for entries, columns, attr in ((rule.inputEntries, input_columns, 'input'),
                                           (rule.outputEntries, output_columns, 'output')):
                used = set()
                for cell in entries:
                    column = getattr(cell, attr)
                    check_id(cell.id, row)
                    if column in used:
                        raise ValueError(f"{row}: repeated {attr} column {column.id!r}")
                    used.add(column)
                if used != columns:
                    unknown = used - columns
                    if unknown:
                        ids = sorted(col.id for col in unknown)
                        raise ValueError(f"{row}: undefined {attr} columns {ids!r}")
                    # Old snapshots can legitimately contain fewer cells than columns.
                    if not legacy_snapshot:
                        missing = sorted(col.id for col in columns - used)
                        raise ValueError(f"{row}: missing {attr} columns {missing!r}")
            if len(rule.annotations) > len(self.annotations):
                raise ValueError(f"{row}: more annotation entries than annotation columns")
