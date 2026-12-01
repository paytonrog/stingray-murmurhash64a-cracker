"""Shared harness of the tool tests: small random inputs with planted answers, and the checks against the reference.

A case is a product of part files (every concatenation of one line from each part) with some candidates "planted":
their hashes go into the targets with random decoys. A tool passes when it reports every plant it is able to (per the
tool's documented limits, given as a filter) and nothing that is not a product member with a target hash. The plants
are picked by index, so no product is ever expanded; checks re-hash with the reference in tests/support.py.
"""
import os
import random

from . import support as S

ALPHA = 'abcdefghijklmnopqrstuvwxyz0123456789_/'


def word(rng, lo, hi, alpha=ALPHA):
    return ''.join(rng.choice(alpha) for _ in range(rng.randint(lo, hi)))


def uniq(xs):
    return list(dict.fromkeys(xs))


class Case:
    def __init__(self, name, parts, rng, nplants=12):
        self.name = name
        self.parts = [uniq(p) for p in parts]
        self.sets = [set(p) for p in self.parts]
        self.size = S.product_size(self.parts)
        self.plants = uniq(''.join(rng.choice(p) for p in self.parts) for _ in range(nplants))
        self.plants = [x for x in self.plants if x]          # the empty name hashes to 0, which no tool targets
        self.decoys = [rng.getrandbits(64) for _ in range(200)]

    def is_member(self, s):
        return S.in_product(s, self.sets)

    def files(self, d, prefix='p'):
        return [S.write_lines(os.path.join(d, '%s%d.txt' % (prefix, i)), p) for i, p in enumerate(self.parts)]

    def __repr__(self):
        return '<case %s: %d parts, %d candidates, %d plants>' % (self.name, len(self.parts), self.size, len(self.plants))


def product_cases(seed=1, big=False):
    """Product shapes every product tool must handle: empty strings, a single part, single-entry parts, entries of 8 and
    16 bytes, many lengths in one part, names longer than 255 bytes, a part line longer than 255 bytes, five parts.
    big=True makes the last parts larger (GPU runs)."""
    rng = random.Random(seed)
    k = 20 if big else 1
    cases = [
        Case('one part, lengths 1-40', [[word(rng, 1, 40) for _ in range(300 * k)]], rng),
        Case('empty strings in every part', [[''] + [word(rng, 0, 9) for _ in range(12)],
                                             [''] + [word(rng, 1, 5) for _ in range(6)],
                                             [''] + [word(rng, 0, 17) for _ in range(150 * k)]], rng),
        Case('single-entry parts', [['content/'], [word(rng, 3, 12) for _ in range(200 * k)], ['_end']], rng),
        Case('block-aligned entries', [[word(rng, 8, 8) for _ in range(9)], [word(rng, 16, 16) for _ in range(9)],
                                      [word(rng, 8, 8) for _ in range(200 * k)]], rng),
        Case('many lengths in the last part', [[word(rng, 1, 7) for _ in range(20)],
                                              [word(rng, n % 64 + 1, n % 64 + 1) for n in range(400 * k)]], rng),
        Case('names longer than 255 bytes', [[word(rng, 120, 200) for _ in range(8)],
                                            [word(rng, 100, 250) for _ in range(100 * k)]], rng),
        Case('a part line over 255 bytes', [[word(rng, 1, 9) for _ in range(10)],
                                           [word(rng, 256, 300) for _ in range(3)] + [word(rng, 1, 30) for _ in
                                                                                     range(100 * k)]], rng),
        Case('five parts', [[word(rng, 0, 3) for _ in range(4)], [word(rng, 1, 7) for _ in range(5)],
                            ['_', '/', ''], [word(rng, 1, 9) for _ in range(6)], [word(rng, 2, 20) for _ in
                                                                                  range(60 * k)]], rng),
    ]
    # make sure a plant uses a line over 255 bytes where there is one (tools that skip such lines must not report it)
    c = cases[6]
    c.plants.append(c.parts[0][0] + c.parts[1][0])
    return cases


def max_line(parts):
    return max((len(x.encode()) for p in parts for x in p), default=0)


def plant_parts_of(case, plant):
    """One split of the plant into part entries (the first found), or None."""
    def rec(s, i):
        if i == len(case.parts):
            return [] if s == '' else None
        for x in sorted(case.sets[i], key=len, reverse=True):
            if s.startswith(x):
                r = rec(s[len(x):], i + 1)
                if r is not None:
                    return [x] + r
        return None
    return rec(plant, 0)


def reachable_skip_long(case, plant, limit=255):
    """A plant is reachable for a tool that skips part lines over `limit` bytes if some split avoids such lines."""
    short = [{x for x in s if len(x.encode()) <= limit} for s in case.sets]
    return S.in_product(plant, short)


def check(tc, case, reported, targets, hashfn, want, tool):
    """reported: iterable of str. Every wanted plant must be reported; every report must be a product member whose
    hash is a target."""
    reported = set(reported)
    missing = [p for p in want if p not in reported]
    if missing:
        tc.fail('%s missed %d of %d plants in %r, e.g. %r' % (tool, len(missing), len(want), case, missing[:3]))
    tset = set(targets)
    for r in reported:
        if hashfn(r) not in tset:
            tc.fail('%s reported %r, whose hash is not a target' % (tool, r[:80]))
        if not case.is_member(r):
            tc.fail('%s reported %r, which is not in the product' % (tool, r[:80]))


def names_from(path, col=2):
    return {b.decode('utf-8', 'surrogateescape') for b in S.read_hits(path, col)}
