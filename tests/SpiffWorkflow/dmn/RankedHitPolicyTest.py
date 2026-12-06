# Copyright (C) 2026 Sartography
# SPDX-License-Identifier: LGPL-3.0-or-later

import unittest
from copy import deepcopy
from dataclasses import replace
from unittest.mock import patch

from SpiffWorkflow import TaskState
from SpiffWorkflow.bpmn.exceptions import WorkflowTaskException
from SpiffWorkflow.dmn.engine.standards import StandardsDecision

from .SingleHitPolicyTest import table
from .StandardsDecisionTest import ADAPTERS, DATA, XML, bind, ready


OFFERS = (DATA / 'policy_offers.dmn').read_bytes()


def offers(decision):
    return OFFERS.replace(f'<decision id="{decision}"'.encode(), b'<decision id="scores"')


class RankedHitPolicyTest(unittest.TestCase):
    def test_compound_rank_ties_and_edited_order(self):
        xml = offers('rank')
        result = bind(xml).evaluate({'rating': 4})
        self.assertEqual(result.value, {'route': 'review', 'level': 2, 'note': 'third'})
        self.assertEqual(result.rule_ids, ('allow', 'review', 'expedite', 'tied'))
        edited = xml.replace(b'"review", "allow"', b'"allow", "review"')
        self.assertEqual(bind(edited).evaluate({'rating': 4}).value, {'route': 'allow', 'level': 2, 'note': 'first'})
        self.assertEqual(bind(xml).evaluate({'rating': 0}), (None, ()))

    def test_output_order_keeps_tied_rows_and_their_unranked_fields(self):
        xml = offers('rank').replace(b'PRIORITY', b'OUTPUT ORDER')
        for adapter in ADAPTERS:
            with self.subTest(adapter=adapter[0].__name__):
                workflow, codec, _ = ready(adapter, xml)
                for run in (workflow, codec.deserialize_json(codec.serialize_json(workflow))):
                    with patch.object(run.script_engine, 'evaluate', side_effect=AssertionError('Python called')):
                        run.do_engine_steps()
                    self.assertEqual([row['note'] for row in run.data['decision']['scores']],
                                     ['third', 'fourth', 'second', 'first'])
                    self.assertEqual(run.data['decision']['keep'], 7)
        edited = xml.replace(b'"review", "allow"', b'"allow", "review"')
        result = bind(edited).evaluate({'rating': 4})
        self.assertEqual([row['note'] for row in result.value], ['first', 'third', 'fourth', 'second'])
        self.assertEqual(result.rule_ids, ('allow', 'review', 'expedite', 'tied'))

    def test_priority_follows_column_definitions_when_cells_are_bound_by_identity(self):
        source = bind(offers('rank'))
        rows = tuple(row._replace(outputEntries=tuple(reversed(row.outputEntries))) for row in source.decision_table.rules)
        decision = StandardsDecision(replace(source.decision_table, rules=rows), source.output_path)
        self.assertEqual(decision.evaluate({'rating': 2}).value, {'route': 'review', 'level': 1, 'note': 'second'})

    def test_declared_values_and_no_match_default(self):
        xml = table('PRIORITY', defaults=['9']).replace(
            b'<defaultOutputEntry>', b'<outputValues><text>9, 2</text></outputValues><defaultOutputEntry>')
        self.assertEqual(bind(xml).evaluate({'rating': 0}), (9, ()))
        self.assertEqual(bind(xml).evaluate({'rating': 4}), (9, ('low', 'high')))
        with self.assertRaisesRegex(ValueError, 'ranked output column'):
            bind(table('PRIORITY'))
        with self.assertRaisesRegex(ValueError, 'ranked output column'):
            bind(table('OUTPUT ORDER'))
        ordered = bind(xml.replace(b'PRIORITY', b'OUTPUT ORDER'))
        self.assertEqual(ordered.evaluate({'rating': 0}), (9, ()))
        self.assertEqual(ordered.evaluate({'rating': 4}).value, [9, 2])
        with self.assertRaisesRegex(ValueError, 'output.*allowed values'):
            bind(xml.replace(b'>9, 2<', b'>9, 1<')).evaluate({'rating': 4})
        restricted = xml.replace(b'</inputExpression>', b'</inputExpression><inputValues><text>2, 3</text></inputValues>')
        with self.assertRaisesRegex(ValueError, 'input.*allowed values'):
            bind(restricted).evaluate({'rating': 4})

    def test_any_compares_feel_types_at_every_depth(self):
        xml = (XML.replace(b'COLLECT', b'ANY').replace(b'name="score" typeRef="number"', b'name="score"')
               .replace(b'>2</text></outputEntry>', b'>[1, null]</text></outputEntry>'))
        for expression in (b'[1.0, null]', b'[true, null]'):
            decision = bind(xml.replace(b'>9</text></outputEntry>', b'>' + expression + b'</text></outputEntry>'))
            if b'true' in expression:
                with self.assertRaisesRegex(ValueError, "ANY rules 'low' and 'high' must have the same output"):
                    decision.evaluate({'rating': 4})
            else:
                self.assertEqual(decision.evaluate({'rating': 4}), ([1, None], ('low', 'high')))

    def test_both_adapters_use_feel_after_restore_and_preserve_data_on_conflict(self):
        allowed = {'route': 'allow', 'detail': 1}
        ranked = {'route': 'review', 'level': 2, 'note': 'third'}
        for adapter in ADAPTERS:
            for decision, rating, expected in (('rank', 4, ranked), ('agree', 2, allowed), ('agree', 3, 'conflict')):
                with self.subTest(adapter=adapter[0].__name__, decision=decision, rating=rating):
                    workflow, codec, _ = ready(adapter, offers(decision))
                    workflow.get_next_task(state=TaskState.READY).set_data(rating=rating)
                    for run in (workflow, codec.deserialize_json(codec.serialize_json(workflow))):
                        task = run.get_next_task(state=TaskState.READY)
                        with patch.object(run.script_engine, 'evaluate', side_effect=AssertionError('Python called')):
                            if expected == 'conflict':
                                before = deepcopy(task.data)
                                with self.assertRaisesRegex(WorkflowTaskException, "ANY rules 'original' and 'different'"):
                                    task.run()
                                self.assertEqual(task.data, before)
                            else:
                                run.do_engine_steps()
                                self.assertEqual(run.data['decision'], {'scores': expected, 'keep': 7})
