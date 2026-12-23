"""Synthetic source observations for read-only assembly planning."""

import unittest
from copy import deepcopy

import test_assembly_plan


def alignment():
    points = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]]
    return dict(landmarks={str(i): dict(source=list(p), reference=list(p)) for i, p in enumerate(points)},
                scale=[1, 1], position_tolerance=0.01, scale_tolerance=0.01)


def candidate(view, visibility, *, kind='view', effort=1):
    return dict(view=view, kind=kind, source_revision='source-1', unit='mm',
                effort=dict(value=effort, unit='min'), reference_axes='world XYZ',
                independent_reference='gauged reference landmarks',
                visibility_evidence='synthetic view coverage', visibility=visibility,
                registration=alignment())


class ObservationCases(unittest.TestCase):
    def setUp(self):
        fixture = test_assembly_plan.AssemblyPlanning()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        self.entry = fixture.entry
        del self.entry['inventory']['flange']
        self.entry['observations'] = dict(handedness=dict(
            boundaries=['hidden-bore'], operation_revision='observation-1',
            candidates=[candidate('front', {'hidden-bore': 'obscured'})]))
        self.request = self.entry['observations']['handedness']

    def test_occluded_replay_and_new_section_keep_other_feature_available(self):
        self.entry['attempts'] = [dict(feature='handedness', state='ASSESSED',
                                       last_valid_result={'scope': 'exterior'})]
        for _ in range(2):
            planned = self.fixture.plan()
            node = planned['occurrences'][0]['checks']['handedness']
            self.assertEqual(node['assessment']['state'], 'OPEN')
            self.assertEqual(node['observation_review']['candidates'][0]['visibility']['hidden-bore'], 'obscured')
            self.assertEqual(node['last_valid_result']['scope'], 'exterior')
            self.assertEqual(planned['next_operation']['feature'], 'body')
        candidates = self.request['candidates']
        candidates.append(candidate('section-A', {'hidden-bore': 'visible'}, kind='section'))
        scheduled = self.fixture.plan()
        self.assertEqual(scheduled['next_operation']['observation']['view'], 'section-A')
        attempt = self.entry['attempts'][0]
        attempt.update(scheduled['next_operation'])
        self.assertEqual(self.fixture.plan()['next_operation']['feature'], 'body')
        attempt_identity = attempt['observation_sha256']
        candidates[-1] = dict(candidates[-1], source_revision='source-2')
        next_assessment = self.fixture.plan()['next_operation']
        self.assertNotEqual(next_assessment['observation_sha256'], attempt_identity)
        attempt.update(next_assessment)
        self.assertEqual(self.fixture.plan()['next_operation']['feature'], 'body')

    def test_mirror_conflicting_scale_and_deterministic_ranking(self):
        self.request['boundaries'].append('seat')
        visible = {'hidden-bore': 'visible', 'seat': 'visible'}
        left = candidate('mirror', visible, effort=0)
        source = left['registration']['landmarks']['1']['source']
        source[0] = -source[0]
        scale = candidate('scale', visible, effort=0)
        scale['registration']['scale'][0] = 2
        low = candidate('one', {'seat': 'visible'}, effort=0)
        good = candidate('section-B', visible, kind='section')
        alternate = deepcopy(dict(good, view='section-C'))
        expensive = deepcopy(dict(good, view='section-0'))
        expensive['effort']['value'] = 2
        self.request['candidates'].extend([left, scale, low, good, alternate, expensive])
        result = self.fixture.plan()
        review = result['occurrences'][0]['checks']['handedness']['observation_review']
        rows = {row['view']: row['registration_check'] for row in review['candidates']}
        self.assertEqual(review['selected']['view'], 'section-B')
        self.assertFalse(rows['mirror']['handedness_matches'])
        self.assertEqual(rows['scale']['result'], 'FAIL')

    def test_removed_request_retains_assessed_history_and_independent_operation(self):
        section = candidate('section-A', {'hidden-bore': 'visible'}, kind='section')
        self.request['candidates'].append(section)
        first = self.fixture.plan()['next_operation']
        self.entry['attempts'] = [dict(first, state='ASSESSED', observation_result='OBSCURED',
                                       last_valid_result={'scope': 'exterior'})]
        section['source_revision'] = 'source-2'
        second = self.fixture.plan()['next_operation']
        self.assertNotEqual(first['observation_sha256'], second['observation_sha256'])
        self.entry['attempts'].append(dict(second, state='ASSESSED'))
        self.assertEqual(self.fixture.plan()['next_operation']['feature'], 'body')
        del self.entry['observations']['handedness']
        result = self.fixture.plan()
        self.assertEqual(result['next_operation']['feature'], 'body')
        self.assertEqual(result['occurrences'][0]['checks']['handedness']['last_valid_result'],
                         {'scope': 'exterior'})

    def test_null_visibility_leaves_independent_operation_available(self):
        self.request['candidates'].append(candidate('section-A', None, kind='section'))
        result = self.fixture.plan()
        self.assertEqual(result['next_operation']['feature'], 'body')
        node = result['occurrences'][0]['checks']['handedness']
        self.assertEqual(node['assessment']['state'], 'OPEN')
        self.assertIn('no eligible observation', node['stop_reason'])
        row = next(row for row in node['observation_review']['candidates'] if row['view'] == 'section-A')
        self.assertIn('Visibility must be an object', row['rejection_reason'])

    def test_malformed_digest_or_registration_does_not_hide_valid_sibling(self):
        malformed = candidate('broken', {'hidden-bore': 'visible'})
        del malformed['source_revision']  # Cannot form the observation digest.
        registration_bad = candidate('bad-registration', {'hidden-bore': 'visible'})
        del registration_bad['registration']['landmarks']['0']
        good = candidate('section-valid', {'hidden-bore': 'visible'}, kind='section')
        self.request['candidates'] = [malformed, registration_bad, good]
        result = self.fixture.plan()
        node = result['occurrences'][0]['checks']['handedness']
        review = node['observation_review']
        rows = {row['view']: row for row in review['candidates']}
        self.assertEqual(review['selected']['view'], 'section-valid')
        self.assertIn('source_revision', rows['broken']['rejection_reason'])
        self.assertIn('four named independent landmarks', rows['bad-registration']['rejection_reason'])

    def test_incompatible_length_unit_is_rejected_without_blocking_compatible_candidate(self):
        inches = candidate('inches', {'hidden-bore': 'visible'})
        inches['unit'] = 'in'
        self.request['candidates'] = [inches, candidate('millimetres', {'hidden-bore': 'visible'})]
        review = self.fixture.plan()['occurrences'][0]['checks']['handedness']['observation_review']
        rows = {row['view']: row for row in review['candidates']}
        self.assertEqual(review['selected']['view'], 'millimetres')
        self.assertIn('incompatible', rows['inches']['rejection_reason'])


if __name__ == '__main__':
    unittest.main()
