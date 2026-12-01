"""games/hd2/rules/bones.py on synthetic units: each candidate source finds its planted name, and a candidate only
counts in a unit that has the hash itself (per-unit scoping)."""
import importlib.util
import os
import sys
import unittest

from . import support as S

sys.path.insert(0, os.path.join(S.ROOT, 'loop'))
_spec = importlib.util.spec_from_file_location('hd2_bones_rule', os.path.join(S.ROOT, 'games', 'hd2', 'rules', 'bones.py'))
B = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(B)


def h(n):
    return S.ref_thin32(n)


def world(spec, unames=None, hide=()):
    """spec {unit: [joint names]} -> (units, known, unames); names in `hide` are unnamed (hash only)."""
    units, known = {}, {}
    for u, names in spec.items():
        units[u] = [h(n) for n in names]
        for n in names:
            if n not in hide:
                known[h(n)] = n
    return units, known, dict(unames or {})


def hits_of(spec, unames=None, hide=(), sources=B.SOURCES):
    units, known, un = world(spec, unames, hide)
    ctx = B.Ctx(units, known, un)
    hits, tried, _ = B.run_rule(ctx, sources=sources)
    return {(u, n): src for u, hh, n, src, r in hits}, ctx, tried


class BonesRule(unittest.TestCase):
    def test_series_completion(self):
        spec = {'a1': ['root', 'antenna_extend_1', 'antenna_extend_2', 'antenna_extend_4', 'antenna_extend_7',
                       'banner_02', 'banner_05']}
        got, _, _ = hits_of(spec, hide={'antenna_extend_7', 'banner_05'})
        self.assertIn(('a1', 'antenna_extend_7'), got)
        self.assertIn(('a1', 'banner_05'), got)
        self.assertIn('sibling', got[('a1', 'antenna_extend_7')])

    def test_side_swap(self):
        spec = {'a1': ['root', 'l_front_engine_pitch', 'r_front_engine_pitch', 'arm_left_upper', 'arm_right_upper']}
        got, _, _ = hits_of(spec, hide={'r_front_engine_pitch', 'arm_right_upper'})
        self.assertIn(('a1', 'r_front_engine_pitch'), got)
        self.assertIn(('a1', 'arm_right_upper'), got)

    def test_unit_name_wrapper(self):
        # three named units teach the wrapper g_{L}_LOD1; the fourth has its own g_<leaf>_LOD1 unnamed
        spec, unames = {}, {}
        for i, leaf in enumerate(['crate_small_01', 'barrel_red_02', 'lamp_post_03', 'tv_set_04']):
            u = 'u%d' % i
            spec[u] = ['root', 'g_%s' % leaf, 'g_%s_LOD1' % leaf]
            unames[u] = 'content/props/p%d/%s' % (i, leaf)
        got, _, _ = hits_of(spec, unames, hide={'g_tv_set_04_LOD1', 'g_tv_set_04'}, sources=('unitname',))
        self.assertIn(('u3', 'g_tv_set_04_LOD1'), got)
        self.assertIn(('u3', 'g_tv_set_04'), got)

    def test_neighbour_transfer(self):
        # unnamed units: b1 shares most known joints with a1, whose antenna series runs 1..3; b1 has antenna_extend_5
        common = ['root', 'body', 'hatch_lid', 'turret_yaw', 'turret_pitch']
        spec = {'a1': common + ['antenna_extend_1', 'antenna_extend_2', 'antenna_extend_3'],
                'b1': common + ['antenna_extend_5'],
                'c1': ['root', 'wheel_fl', 'wheel_fr']}
        got, _, _ = hits_of(spec, hide={'antenna_extend_5'}, sources=('neighbour',))
        self.assertIn(('b1', 'antenna_extend_5'), got)
        # source 1 alone can't: b1 knows no antenna name
        got1, _, _ = hits_of(spec, hide={'antenna_extend_5'}, sources=('sibling',))
        self.assertNotIn(('b1', 'antenna_extend_5'), got1)

    def test_per_unit_scoping(self):
        # x_7's hash is unnamed in unit b, but only unit a knows the series x_1..x_3: a's candidate x_7 must not count
        spec = {'a': ['root', 'x_1', 'x_2', 'x_3'], 'b': ['spine', 'x_7']}
        units, known, un = world(spec, hide={'x_7'})
        ctx = B.Ctx(units, known, un)
        self.assertEqual(ctx.todo, ['b'])
        hits, tried, _ = B.run_rule(ctx, sources=('sibling',))
        self.assertEqual(hits, [])
        # the same candidates checked for unit a (as if a had the hash) would hit: the scoping is what rejects it
        self.assertIn('x_7', ctx.cands('a', 'sibling'))

    def test_expected_and_conflicts(self):
        spec = {'a': ['root', 'x_1', 'x_2']}
        got, ctx, tried = hits_of(spec, hide={'x_2'})
        self.assertIn(('a', 'x_2'), got)
        self.assertAlmostEqual(B.expected(ctx, tried, 'a'), tried['a'] * 1 / 2.0 ** 32)
        hits = [('a', 5, 'n1', 'sibling', 1), ('b', 5, 'n2', 'sibling', 1)]
        ctx.units.update({'b': [5]})
        sure, prob, conflicts = B.classify(ctx, hits, tried)
        self.assertEqual(conflicts, {5: {'n1', 'n2'}})
        self.assertEqual(sure + prob, [])

    def test_gpuloop_runs_it_per_unit(self):
        from rulelib import module_has
        rules = os.path.join(S.ROOT, 'games', 'hd2', 'rules')
        self.assertTrue(module_has(os.path.join(rules, 'bones.py'), 'per_unit_run'))
        self.assertFalse(module_has(os.path.join(rules, 'embedded.py'), 'per_unit_run'))


if __name__ == '__main__':
    unittest.main()
