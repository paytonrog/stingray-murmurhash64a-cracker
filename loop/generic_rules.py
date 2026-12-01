#!/usr/bin/env python3
"""Game-independent name rules: candidates built only from the names already known, for any Stingray game.

A game's rule folder uses them through a thin wrapper that calls main() (see games/darktide/rules/generic.py):

    python games/<id>/rules/generic.py gen [RULE,...]                # candidates on stdout -> hashprobe
    python games/<id>/rules/generic.py gen-batch <file> [RULE,...]   # the same as products for `namehash batch`
    python games/<id>/rules/generic.py count [RULE,...]              # candidates per rule, nothing written

RULE,... limits the run to some of the rules below (e.g. NUMBER,SUFFIX).

Every rule takes the known paths (public lists + games/<id>/names/index.tsv) and proposes their missing relatives.
Nothing here reads game files, so it runs on a fresh game as soon as there is a name list and a target list.

  NUMBER   a number in the leaf counts on: every value from 0 to a few past the highest seen in the folder, same
           zero padding (wall_01, wall_02 -> wall_00 .. wall_12).
  SUFFIX   per folder, every stem with every ending seen in that folder, cutting the leaf at its last one and two
           '_' tokens (crate_a_diffuse, crate_b_normal -> crate_a_normal, crate_b_diffuse).
  FAMILY   the same with the endings of all folders under the same parent (sets that share texture or clip endings).
  SWAP     per folder, among leaves with the same number of tokens: one token replaced by the tokens other leaves
           have at that position (run_fwd_left, walk_bwd_left -> run_bwd_left, walk_fwd_left).
  MOVE     a leaf under each sibling folder of its own folder; when the leaf contains its folder's name, that part
           is renamed too (armor/set_a/set_a_torso -> armor/set_b/set_b_torso).
  SELF     <folder>/<folder name> plus the folder's and its parent's endings (crate/crate, crate/crate_diffuse).

Sizes are capped per folder so one huge folder can't blow a rule up; `count` prints what each rule emits.
"""
import collections
import re
import sys

from rulelib import Emit, load_known

MAX_LEAVES = 4000      # SUFFIX/FAMILY: folders with more leaves are skipped for the product rules
MAX_ENDINGS = 400      # endings per folder (FAMILY: per parent), most frequent first
MAX_ALTS = 80          # SWAP: alternatives per token position
MAX_SIBLINGS = 60      # MOVE: sibling folders per parent
MAX_MOVE_LEAVES = 1500  # MOVE: leaves per parent
_num = re.compile(r'\d+')
_ok = re.compile(r'[a-z0-9_/.\-]+')


def known_paths():
    n64, _ = load_known()
    out = collections.defaultdict(set)   # folder -> leaves
    for n in n64.values():
        if '/' in n and _ok.fullmatch(n):
            d, _, b = n.rpartition('/')
            if b:
                out[d].add(b)
    return out


def cut(leaf, k):
    t = leaf.split('_')
    if len(t) <= k:
        return None
    return '_'.join(t[:-k]), '_' + '_'.join(t[-k:])


def rule_number(E, folders):
    for d, leaves in folders.items():
        tops = collections.defaultdict(int)     # (text before the number, text after it, width) -> highest value
        for b in leaves:
            for m in _num.finditer(b):
                key = (b[:m.start()], b[m.end():], len(m.group(0)))
                tops[key] = max(tops[key], int(m.group(0)))
        for (pre, post, w), top in tops.items():
            if w > 4:
                continue
            hi = min(10 ** w - 1, max(top + 4, 12 if w >= 2 else 9))
            E.product(d + '/' + pre, ['%0*d' % (w, v) for v in range(0, hi + 1)], post)


def endings_of(leaves):
    stems, ends = [set(), set()], [collections.Counter(), collections.Counter()]
    for b in leaves:
        for k in (1, 2):
            c = cut(b, k)
            if c:
                stems[k - 1].add(c[0])
                ends[k - 1][c[1]] += 1
    return stems, ends


def rule_suffix(E, folders, family=False):
    per = {d: endings_of(l) for d, l in folders.items() if len(l) <= MAX_LEAVES}
    if family:
        fam = collections.defaultdict(lambda: [collections.Counter(), collections.Counter()])
        for d, (_, ends) in per.items():
            p = d.rpartition('/')[0]
            for k in (0, 1):
                fam[p][k].update(ends[k].keys())      # count folders, not files
    for d, (stems, ends) in per.items():
        for k in (0, 1):
            if family:
                c = fam[d.rpartition('/')[0]][k]
                e = [x for x, n in c.most_common(MAX_ENDINGS) if n >= 2 and x not in ends[k]]
            else:
                e = [x for x, _ in ends[k].most_common(MAX_ENDINGS)]
            if stems[k] and e:
                E.product(d + '/', sorted(stems[k]), e)


def rule_swap(E, folders):
    for d, leaves in folders.items():
        by_len = collections.defaultdict(list)
        for b in leaves:
            by_len[b.count('_') + 1].append(b.split('_'))
        for n, rows in by_len.items():
            if n < 2 or len(rows) < 2 or len(rows) > MAX_LEAVES:
                continue
            alts = [collections.Counter(r[i] for r in rows) for i in range(n)]
            for i in range(n):
                a = [x for x, _ in alts[i].most_common(MAX_ALTS)]
                if len(a) < 2:
                    continue
                heads = sorted({('_'.join(r[:i]), '_'.join(r[i + 1:])) for r in rows})
                for h, t in heads:
                    E.product(d + '/' + (h + '_' if h else ''), a, ('_' + t) if t else '')


def rule_move(E, folders):
    kids = collections.defaultdict(list)
    for d in folders:
        p, _, b = d.rpartition('/')
        if p:
            kids[p].append(b)
    for p, ch in kids.items():
        if len(ch) < 2 or len(ch) > MAX_SIBLINGS:
            continue
        plain, renamed = set(), set()
        for c in ch:
            for b in folders[p + '/' + c]:
                if c in b and len(c) >= 3:
                    renamed.add(tuple(b.split(c)))     # leaf with the folder name cut out
                else:
                    plain.add(b)
        if plain and len(plain) <= MAX_MOVE_LEAVES:
            E.product(p + '/', [c + '/' for c in ch], sorted(plain))
        if renamed and len(renamed) <= MAX_MOVE_LEAVES:
            for c in ch:
                E.lines(p + '/' + c + '/' + c.join(parts) for parts in renamed)


def rule_self(E, folders):
    per = {d: endings_of(l)[1] for d, l in folders.items() if len(l) <= MAX_LEAVES}
    fam = collections.defaultdict(collections.Counter)
    for d, ends in per.items():
        fam[d.rpartition('/')[0]].update(set(ends[0]) | set(ends[1]))
    for d in folders:
        b = d.rpartition('/')[2]
        c = fam[d.rpartition('/')[0]]
        e = [''] + [x for x, _ in c.most_common(MAX_ENDINGS)]
        E.product(d + '/' + b, e)


RULES = [('NUMBER', rule_number), ('SUFFIX', rule_suffix), ('FAMILY', lambda E, f: rule_suffix(E, f, True)),
         ('SWAP', rule_swap), ('MOVE', rule_move), ('SELF', rule_self)]


def run(E, only=None):
    folders = known_paths()
    out = []
    for name, fn in RULES:
        if only and name not in only:
            continue
        before = E.count
        fn(E, folders)
        out.append((name, E.count - before))
    return out


class _Count(Emit):
    """Counts without writing."""
    def product(self, *parts):
        n = 1
        for p in parts:
            n *= len(p) if isinstance(p, (list, tuple)) else 1
        self.count += n

    def line(self, s):
        self.count += 1


def gen(only=None):
    E = Emit()
    run(E, only)
    E.close()


def gen_batch(path, only=None):
    E = Emit(path)
    run(E, only)
    E.close()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    cmd, args = (argv[0], argv[1:]) if argv else ('gen', [])
    if cmd == 'gen-batch':
        if not args:
            sys.exit(__doc__)
        path, args = args[0], args[1:]
    only = set(args[0].split(',')) if args else None
    if cmd == 'count':
        for name, n in run(_Count(), only):
            print('%-8s %15d' % (name, n))
    elif cmd == 'gen':
        gen(only)
    elif cmd == 'gen-batch':
        gen_batch(path, only)
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
