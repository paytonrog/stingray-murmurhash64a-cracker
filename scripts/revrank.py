"""Rank gpusolve review lines (<out>.solve.tsv) so real names with a new word don't get lost.

gpusolve's -vocab gate sends every hit whose leaf has a word outside the vocab to the review file. Real names hide
there when they carry one new word (e.g. stunbomb, chimney, swirl). This script prints, per file:
  1. ALL-KNOWN: leaves whose words are all used in some known name, and
  2. ONE-NEW: leaves with exactly one unseen word (3+ letters), ranked by how word-like that word is under a
     letter-trigram model trained on the leaf words of every known name. Real words rank at the top; solver
     filler (lightwalherryex, colorctreefleys) ranks below them.
Read the top of each list by hand. Never merge from here blindly: a ranked line is a candidate, not a hit.

usage: python scripts/revrank.py [-n 20] [-p] <file.solve.tsv> [...]
  -p / --path: look at the words of the whole path, not only the last part. Use it for folder-solve and middle-solve
  runs, where the solved bytes sit in a folder name and the leaf is known (e.g. horde_mode, floor_assets).
"""
import argparse
import collections
import math
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'loop'))
import paths  # noqa: E402,F401
from rulelib import load_known  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('-n', type=int, default=20, help='lines to show per list (default 20)')
    ap.add_argument('-p', '--path', action='store_true', help='rank words anywhere in the path (folder-solve runs)')
    ap.add_argument('files', nargs='+')
    a = ap.parse_args()

    n64, _ = load_known()
    words = set()
    for n in n64.values():
        for t in re.split(r'[^a-z0-9]+', (n if a.path else n.rsplit('/', 1)[-1]).lower()):
            if t:
                words.add(t)
    tri, bi = collections.Counter(), collections.Counter()
    for t in words:
        s = '^' + t + '$'
        for i in range(len(s) - 2):
            tri[s[i:i + 3]] += 1
            bi[s[i:i + 2]] += 1

    def score(t):
        s = '^' + t + '$'
        return sum(math.log((tri[s[i:i + 3]] + 0.1) / (bi[s[i:i + 2]] + 3.7)) for i in range(len(s) - 2)) / (len(s) - 2)

    for fn in a.files:
        allk, one, total = [], [], 0
        for line in open(fn, encoding='utf-8', errors='replace'):
            p = line.rstrip('\n').split('\t')
            if len(p) < 3:
                continue
            total += 1
            part = p[2] if a.path else p[2].rsplit('/', 1)[-1]
            toks = [t for t in re.split(r'[^a-z0-9]+', part.lower()) if t]
            new = [t for t in toks if t not in words and not t.isdigit()]
            if not new:
                if sum(len(t) >= 3 for t in toks) >= 2:
                    allk.append(p)
            elif len(new) == 1 and len(new[0]) >= 3:
                one.append((score(new[0]), new[0], p))
        one.sort(key=lambda r: -r[0])
        print('== %s: %d review lines, %d all-known, %d with one new word' % (fn, total, len(allk), len(one)))
        print('-- ALL-KNOWN')
        for p in allk[:a.n]:
            print('   %s\t%s\t%s' % (p[0], p[1], p[2]))
        print('-- ONE-NEW (score, new word, line)')
        for s, w, p in one[:a.n]:
            print('   %.2f\t%-14s\t%s\t%s' % (s, w, p[1], p[2]))


if __name__ == '__main__':
    main()
