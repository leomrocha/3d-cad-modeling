"""Prescribed assembly paths, checkpoint identity, and bounded order search."""

from copy import deepcopy
import unittest

import test_assembly_plan
from cad_review import review


def material(low, high, *, role='permanent', geometry='boxes'):
    return dict(kind=role, geometry=geometry, boxes=[[low, high]],
                revision='fixture-v1', frame='fixture XYZ', source='synthetic bounded geometry')


def task(name, action, part, *, after=(), move=None, **extra):
    row = dict(id=name, action=action, part=part, after=list(after), requires_active=[],
               requires_absent=[], tools=[], supports=[], constraints_source='synthetic procedure')
    if move is not None:
        row['motion'] = dict(kind='translation', displacements={part: move}, required_gap=0,
                             uncertainty=0, coverage='fixture path survey')
    return dict(row, **extra)


def pin_job():
    pin = material([0, 0, 0], [1, 1, 1])
    cover = material([2, 0, 0], [3, 1, 1])
    base = material([10, 0, 0], [11, 1, 1])
    return dict(unit='mm', occurrences=dict(pin=pin, cover=cover, base=base), initial=['base'],
                tasks=[task('pin', 'place', 'pin', move=[4, 0, 0], duration_s=2),
                       task('cover', 'place', 'cover', move=[0, 0, 0],
                            duration_by_previous_s={'START': 1, 'pin': 2})],
                joints={}, coverage='fixture assembly scope')


def evaluate(operation, **inputs):
    return review(dict(operation=operation, inputs=inputs))['result']


class AssemblySearch(unittest.TestCase):
    def assert_order_verdicts(self, job, expected):
        order = [row['id'] for row in job['tasks']]
        checked = evaluate('check-order', **job, order=order)
        searched = evaluate('find-order', job=job, budget=20, candidate=order)
        self.assertEqual((checked['result'], searched['result']), (expected, expected),
                         (checked, searched))
        return checked

    def test_withdrawal_requires_a_clear_nonzero_path(self):
        job = dict(unit='mm', occurrences={
            'tool': material([0, 0, 0], [1, 1, 1], role='tool'),
            'base': material([2, 0, 0], [3, 1, 1]),
        }, initial=['tool', 'base'], joints={}, coverage='fixture assembly scope', tasks=[
            task('release', 'release', 'tool'),
            task('withdraw', 'withdraw', 'tool', after=['release'], move=[0, 0, 0]),
        ])
        for travel, verdict in [(0, 'FAIL'), (4, 'FAIL'), (-4, 'PASS')]:
            with self.subTest(travel=travel):
                job['tasks'][1]['motion']['displacements']['tool'][0] = travel
                self.assert_order_verdicts(job, verdict)
        support = dict(occurrence='tool', revision='fixture-v1', state='fixed', source='fixture')
        job['tasks'].insert(1, task('work', 'work', 'base', after=['release'], supports=[support]))
        job['tasks'][2]['after'] = ['work']
        self.assert_order_verdicts(job, 'FAIL')

    def test_fixed_support_cannot_move_in_the_supported_task(self):
        job = pin_job()
        support = dict(occurrence='base', revision='fixture-v1', state='fixed', source='fixture')
        pin = job['tasks'][0]
        pin['supports'].append(support)
        self.assert_order_verdicts(job, 'PASS')
        pin['motion']['displacements']['base'] = [1, 0, 0]
        checked = self.assert_order_verdicts(job, 'FAIL')
        self.assertEqual(checked['stages'][-1]['moving_supports'], ['base'])

    def test_support_requires_the_fixed_state(self):
        job = pin_job()
        support = dict(occurrence='base', revision='fixture-v1', source='fixture')
        job['tasks'][0]['supports'].append(support)
        for state in ('missing', 'moving', None):
            with self.subTest(state=state):
                support['state'] = state
                checked = self.assert_order_verdicts(job, 'OPEN')
                self.assertIn('Support base', checked['stages'][-1]['reason'])
        support['state'] = 'fixed'
        self.assert_order_verdicts(job, 'PASS')

    def test_joint_task_identity_participants_and_withdrawals(self):
        job = pin_job()
        job['initial'] = ['pin', 'cover', 'base']
        job['tasks'] = [
            task('engage', 'engage', 'pin', joint='other', participants=['cover', 'base']),
            task('lock', 'lock', 'pin', after=['engage'], joint='other', participants=['cover', 'base']),
        ]
        job['joints'] = dict(j1=dict(engage='engage', lock='lock',
                                     participants=['pin', 'base'], integral_evidence='fixture'))
        self.assert_order_verdicts(job, 'OPEN')
        for row in job['tasks']:
            row['joint'] = 'j1'
        self.assert_order_verdicts(job, 'OPEN')
        for row in job['tasks']:
            row['participants'] = ['base', 'pin']
        self.assert_order_verdicts(job, 'PASS')
        job['joints']['j1']['withdrawals'] = ['absent']
        self.assert_order_verdicts(job, 'OPEN')
        job['joints'] = {}
        job['tasks'] = [task('lock', 'lock', 'pin', joint='j1', participants=['pin', 'base'])]
        self.assert_order_verdicts(job, 'OPEN')

    def test_work_only_requires_valid_initial_geometry(self):
        job = pin_job()
        job['occurrences'] = {'base': job['occurrences']['base']}
        job['tasks'] = [task('work', 'work', 'base')]
        del job['occurrences']['base']['source']
        self.assert_order_verdicts(job, 'OPEN')
        job['occurrences']['base']['source'] = 'fixture'
        self.assert_order_verdicts(job, 'PASS')
        job['initial'].append('other')
        job['occurrences']['other'] = deepcopy(job['occurrences']['base'])
        result = self.assert_order_verdicts(job, 'FAIL')
        self.assertEqual(result['initial_checks'][0]['result'], 'FAIL')

    def test_work_only_requires_positive_material_extent_for_a_single_occurrence(self):
        job = pin_job()
        job['tasks'] = [task('work', 'work', 'base')]
        for high in ([1, 1, 1], [2, 2, 1]):
            with self.subTest(high=high):
                job['occurrences'] = {'base': material([1, 1, 1], high)}
                checked = self.assert_order_verdicts(job, 'OPEN')
                self.assertEqual(checked['occurrence'], 'base')
                self.assertIn('positive extent', checked['reason'])
        job['occurrences'] = {'base': material([1, 1, 1], [2, 2, 2])}
        self.assert_order_verdicts(job, 'PASS')

    def test_search_does_not_prune_access_using_incomplete_constraints(self):
        job = pin_job()
        job['tasks'][0].update(requires_absent=['base'], tools=['absent-tool'])
        self.assert_order_verdicts(job, 'OPEN')

    def test_search_rejects_changed_job_even_if_it_now_has_a_cycle(self):
        job = pin_job()
        checkpoint = evaluate('find-order', job=job, budget=1)['checkpoint']
        job['tasks'][0]['after'] = ['pin']
        with self.assertRaisesRegex(ValueError, 'Changed search checkpoint, job or candidate order'):
            evaluate('find-order', job=job, budget=20, checkpoint=checkpoint)
        fresh = evaluate('find-order', job=job, budget=20)
        self.assertEqual((fresh['result'], fresh['full_order_trials']), ('FAIL', 0))

    def test_placement_uncertainty_is_retained_after_motion_and_resume(self):
        job = pin_job()
        order = ['pin', 'cover']
        job['tasks'][0]['motion']['uncertainty'] = 1.5
        checked = self.assert_order_verdicts(job, 'OPEN')
        self.assertEqual(checked['limiting_task'], 'cover')
        self.assertEqual(checked['limiting_witness']['uncertainty'], 1.5)
        prefix = evaluate('check-order', **job, order=order, stop_after='pin')['checkpoint']
        self.assertEqual(prefix['state']['position_uncertainty'], {'pin': 1.5})
        resumed = evaluate('check-order', **job, order=order, checkpoint=prefix)
        self.assertEqual(resumed, checked)
        job['tasks'][0]['motion']['uncertainty'] = 1
        self.assertEqual(evaluate('check-order', **job, order=['cover', 'pin'])['result'], 'OPEN')

    def test_clearance_evidence_requires_a_number_and_a_coverage_source(self):
        job = pin_job()
        motion = job['tasks'][0]['motion']
        motion['uncertainty'] = None
        self.assert_order_verdicts(job, 'OPEN')
        del motion['uncertainty']
        self.assert_order_verdicts(job, 'OPEN')
        motion['uncertainty'] = 0
        motion['coverage'] = {'status': 'INCOMPLETE'}
        self.assert_order_verdicts(job, 'OPEN')
        motion['coverage'] = 'fixture survey'
        job['coverage'] = {'status': 'INCOMPLETE'}
        self.assert_order_verdicts(job, 'OPEN')

    def test_captive_pin_and_single_known_order(self):
        job = pin_job()
        bad = evaluate('check-order', **job, order=['cover', 'pin'])
        self.assertEqual((bad['result'], bad['full_order_trials']), ('FAIL', 1))
        self.assertEqual(bad['limiting_task'], 'pin')
        hit = [row for row in bad['stages'][-1]['motion']['witnesses'] if row['result'] == 'FAIL'][0]
        self.assertEqual(set(hit['pair']), {'pin', 'cover'})
        self.assertEqual(hit['witnesses'][0]['candidate_fraction'], ['1/4', '3/4'])
        good = evaluate('find-order', job=job, budget=20, candidate=['pin', 'cover'])
        self.assertEqual((good['result'], good['full_order_trials']), ('PASS', 1))
        searched = evaluate('find-order', job=job, budget=30, candidate=['cover', 'pin'])
        self.assertEqual([row['result'] for row in searched['trials']], ['FAIL', 'PASS'])
        self.assertEqual(searched['best']['order'], ['pin', 'cover'])

    def test_an_incomplete_supplied_order_does_not_prune_its_extensions(self):
        searched = evaluate('find-order', job=pin_job(), budget=30, candidate=['pin'])
        self.assertEqual(searched['best']['order'], ['pin', 'cover'])
        self.assertEqual(searched['trials'][0]['result'], 'FAIL')

    def test_budget_resume_and_order_specific_checkpoint(self):
        job = pin_job()
        first = evaluate('find-order', job=job, budget=1, candidate=['cover', 'pin'])
        self.assertEqual((first['result'], first['full_order_trials']), ('OPEN', 1))
        saved = first['checkpoint']
        for _ in range(10):
            resumed = evaluate('find-order', job=job, budget=1, candidate=['cover', 'pin'],
                               checkpoint=saved)
            if 'checkpoint' not in resumed:
                break
            self.assertEqual(resumed['work_this_run'], 1)
            saved = resumed['checkpoint']
        self.assertEqual((resumed['result'], resumed['full_order_trials']), ('PASS', 2))
        prefix = evaluate('check-order', **job, order=['pin', 'cover'], stop_after='pin')['checkpoint']
        self.assertEqual(prefix['state']['prefix'], ['pin'])
        self.assertEqual(evaluate('check-order', **job, order=['pin', 'cover'],
                                  checkpoint=prefix)['result'], 'PASS')
        with self.assertRaisesRegex(ValueError, 'checkpoint, job or order'):
            evaluate('check-order', **job, order=['cover', 'pin'], checkpoint=prefix)
        changed = deepcopy(job)
        changed['occurrences']['pin']['revision'] = 'another revision'
        with self.assertRaisesRegex(ValueError, 'checkpoint, job or order'):
            evaluate('check-order', **changed, order=['pin', 'cover'], checkpoint=prefix)

    def test_optimization_keeps_feasible_candidate_then_finds_shorter_order(self):
        job = pin_job()
        job['occurrences']['cover'] = material([2, 2, 0], [3, 3, 1])
        job['tasks'][0]['duration_by_previous_s'] = {'START': 7, 'cover': 2}
        slow = ['pin', 'cover']
        result = evaluate('find-order', job=job, budget=1, candidate=slow, objective='duration_s')
        self.assertEqual(result['best']['duration_s'], 9)
        self.assertFalse(result['optimal'])
        final = evaluate('find-order', job=job, budget=20, candidate=slow, objective='duration_s',
                         checkpoint=result['checkpoint'])
        self.assertEqual(final['result'], 'PASS')
        self.assertTrue(final['optimal'])
        self.assertEqual(final['best']['order'], ['cover', 'pin'])
        self.assertEqual(final['best']['duration_s'], 3)
        del job['tasks'][0]['duration_s']
        del job['tasks'][0]['duration_by_previous_s']['cover']
        incomplete = evaluate('find-order', job=job, budget=20, candidate=slow, objective='duration_s')
        self.assertEqual(incomplete['result'], 'OPEN')
        self.assertFalse(incomplete['optimal'])

    def test_cycles_and_incomplete_constraints(self):
        job = pin_job()
        job['tasks'][0]['after'] = ['cover']
        job['tasks'][1]['after'] = ['pin']
        cycle = evaluate('find-order', job=job, budget=20)
        self.assertEqual((cycle['result'], cycle['full_order_trials']), ('FAIL', 0))
        job['tasks'][1]['after'] = []
        del job['tasks'][0]['supports']
        self.assertEqual(evaluate('find-order', job=job, budget=20)['result'], 'OPEN')
        del job['coverage']
        self.assertEqual(evaluate('find-order', job=job, budget=20)['full_order_trials'], 0)

    def test_early_access_constraint_prunes_only_blocked_prefix(self):
        job = pin_job()
        job['tasks'][0]['requires_absent'] = ['cover']
        final = evaluate('find-order', job=job, budget=20)
        self.assertEqual(final['result'], 'PASS')
        self.assertEqual(final['full_order_trials'], 1)
        self.assertEqual(final['pruned'][0]['prefix'], ['cover', 'pin'])

    def test_seated_part_can_trap_tool_until_cover_installation_moves_later(self):
        job = pin_job()
        job['occurrences'] = dict(
            housing=material([5, 0, 0], [6, 1, 1]),
            base=material([7, 0, 0], [8, 1, 1]),
            tool=material([0, 0, 0], [1, 1, 1], role='tool'),
            cover=material([2, 0, 0], [3, 1, 1]),
        )
        job['initial'] = ['housing', 'base', 'tool']
        seat = task('seat', 'seat', 'housing', move=[1, 0, 0], tools=['tool'],
                    supports=[dict(occurrence='base', revision='fixture-v1', state='fixed',
                                   source='fixture mounting')], seat_contact=dict(
                        dimension=2, source='fixture mating face', **{'with': 'base'}))
        seat['motion']['allow_boundary'] = [['housing', 'base']]
        job['tasks'] = [
            seat, task('work', 'work', 'tool', after=['seat']),
            task('release', 'release', 'tool', after=['work']),
            task('withdraw', 'withdraw', 'tool', after=['release'], move=[4, 0, 0]),
            task('cover', 'place', 'cover', after=['seat'], move=[0, 0, 0]),
        ]
        trapped = ['seat', 'work', 'release', 'cover', 'withdraw']
        cleared = ['seat', 'work', 'release', 'withdraw', 'cover']
        bad = evaluate('check-order', **job, order=trapped)
        self.assertEqual(bad['stages'][0]['seat_contact']['observed_dimension'], 2)
        self.assertEqual(bad['limiting_task'], 'withdraw')
        self.assertEqual(bad['result'], 'FAIL')
        good = evaluate('check-order', **job, order=cleared)
        self.assertEqual(good['result'], 'PASS')
        self.assertNotIn('tool', good['stages'][-1]['active_after'])

    def test_stage_planner_selects_layout_check_without_order_trials(self):
        fixture = test_assembly_plan.AssemblyPlanning()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        job = pin_job()
        for outcome in ('fit', 'clash-list', 'motion', 'check-order', 'find-order'):
            fixture.data['physical_decision'] = dict(outcome=outcome, inputs=job)
            result = fixture.plan()['physical_decision']
            self.assertEqual(result['operation'], outcome)
            self.assertEqual(result['full_order_trials'], 0)
            self.assertEqual(result['state'], 'OPEN' if outcome.endswith('-order') else 'ELIGIBLE')
        fixture.data['stage']['purpose'] = 'interface'
        fixture.data['physical_decision'] = dict(outcome='find-order', inputs=dict(job=job, budget=20))
        held = fixture.plan()['physical_decision']
        self.assertEqual(held['state'], 'OPEN')
        self.assertEqual(held['full_order_trials'], 0)
        self.assertEqual(held['unresolved_features'][0]['feature'], 'face')
        fixture.receipt('face', measurement=dict(unit='mm', value=1))
        planned = fixture.plan()['physical_decision']
        self.assertEqual(planned['state'], 'ELIGIBLE')
        self.assertEqual(review(planned['request'])['result']['result'], 'PASS')

    def test_verified_contradiction_blocks_physical_order_request(self):
        fixture = test_assembly_plan.AssemblyPlanning()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.data['stage'].update(purpose='interface', stop_on_contradiction=True)
        fixture.entry['inventory']['bad'] = fixture.feature(
            'datum', 'interface', priority='contradiction', operation='measure')
        fixture.receipt('face', measurement=dict(unit='mm', value=1))
        fixture.receipt('bad', result='FAIL', measurement=dict(unit='mm', value=1))
        fixture.data['physical_decision'] = dict(
            outcome='find-order', inputs=dict(job=pin_job(), budget=20),
            required_features=[dict(occurrence_path=fixture.entry['path'], feature='face')])
        result = fixture.plan()
        self.assertEqual(result['stop_reason'], 'verified contradiction settles the decision')
        decision = result['physical_decision']
        self.assertEqual((decision['state'], decision['full_order_trials']), ('BLOCKED', 0))
        self.assertNotIn('request', decision)
