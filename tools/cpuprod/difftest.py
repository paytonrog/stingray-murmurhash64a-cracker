"""Differential test for cpuprod: random part lists of awkward shapes (empty strings, every alignment, 1 to 5 parts,
entries longer than 8 and 16 bytes), targets = hashes of random candidates in the product plus decoys.
cpuprod must report exactly the planted candidates; gpuprod is run on the same input when --gpu is given.
  python tools/cpuprod/difftest.py <bin dir> [--gpu]        e.g. bin
--gpu needs an NVIDIA GPU, and this script does not call gpuq itself: wrap the run in it,
  bin/gpuq.exe python tools/cpuprod/difftest.py bin --gpu
A clean run prints "difftest: 60 cases, 0 mismatches" (exit status 0); otherwise one line per mismatch and exit 1.
The empty string can be a part entry, but the empty name itself (hash 0, skipped as a target by both tools) is never
planted.
"""
import os
import random
import subprocess
import sys
import tempfile

M = 0xc6a4a7935bd1e995
MASK = (1 << 64) - 1


def murmur64(b):
    h = (len(b) * M) & MASK
    n = len(b) // 8
    for i in range(n):
        k = int.from_bytes(b[i * 8:i * 8 + 8], 'little')
        k = (k * M) & MASK
        k ^= k >> 47
        k = (k * M) & MASK
        h ^= k
        h = (h * M) & MASK
    t = b[n * 8:]
    if t:
        h ^= int.from_bytes(t, 'little')
        h = (h * M) & MASK
    h ^= h >> 47
    h = (h * M) & MASK
    h ^= h >> 47
    return h


def word(rng, lo, hi):
    return ''.join(rng.choice('abcdefghijklmnopqrstuvwxyz_/0123456789') for _ in range(rng.randint(lo, hi)))


def main():
    bindir = sys.argv[1]
    gpu = '--gpu' in sys.argv
    rng = random.Random(12345)
    bad = 0
    for case in range(60):
        nparts = rng.randint(1, 5)
        parts = []
        for p in range(nparts):
            lo, hi = rng.choice([(0, 3), (1, 7), (0, 9), (5, 20), (8, 8), (16, 16), (0, 40), (1, 1)])
            n = rng.choice([1, 2, 5, 30, 200]) if p < nparts - 1 else rng.choice([1, 3, 50, 2000])
            ws = {word(rng, lo, hi) for _ in range(n)}
            if rng.random() < 0.3:
                ws.add('')
            parts.append(sorted(ws))
        want = set()
        for _ in range(rng.randint(1, 40)):
            want.add(''.join(rng.choice(p) for p in parts))
        want.discard('')        # hash 0 is never a target, so the empty name cannot be found
        # two different combinations can give the same string: fine, it is one name
        with tempfile.TemporaryDirectory() as d:
            files = []
            for i, p in enumerate(parts):
                fn = os.path.join(d, 'p%d.txt' % i)
                open(fn, 'w').write(''.join((w if w else '<empty>') + '\n' for w in p))
                files.append(fn)
            tf = os.path.join(d, 't.txt')
            with open(tf, 'w') as f:
                for w in want:
                    f.write('%016x\n' % murmur64(w.encode()))
                for _ in range(rng.choice([0, 10, 5000])):
                    f.write('%016x\n' % rng.getrandbits(64))
            exe = '.exe'
            for tool in ['cpuprod'] + (['gpuprod'] if gpu else []):
                out = os.path.join(d, tool + '.tsv')
                r = subprocess.run([os.path.join(bindir, tool + exe), tf, out] + files, capture_output=True, text=True)
                got = set()
                if os.path.exists(out):
                    got = {l.rstrip('\n').split('\t', 2)[2] for l in open(out) if l.strip()}
                if got != want:
                    bad += 1
                    print('CASE %d %s MISMATCH: parts %s, missing %d, extra %d' % (
                        case, tool, [len(p) for p in parts], len(want - got), len(got - want)))
                    print('  missing e.g.', sorted(want - got)[:3], ' stderr:', r.stderr.strip()[-200:])
    print('difftest: 60 cases, %d mismatches' % bad)
    sys.exit(1 if bad else 0)


main()
