"""Planted check for `gpuprod -batch`: pick random candidates from a batch file's products (every size class, first,
last and random combinations), add their hashes to a copy of the targets, run the tool, and require every plant back.
  python tools/gpuprod/batch_check.py [--game <id>] <batch.txt> [gpuprod exe]

The targets are the game's work/<game>/targets.tsv plus the plants; the run goes through bin/gpuq.exe with a 6-minute limit.
Needs the GPU."""
import os
import random
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'loop'))
import paths  # noqa: E402  (removes --game from sys.argv)
from hashlookup import murmur64  # noqa: E402

G = paths.BIN
path = sys.argv[1]
exe = sys.argv[2] if len(sys.argv) > 2 else os.path.join(G, 'gpuprod.exe')
random.seed(7)
plants = {}


def pick(parts):
    n = 1
    for p in parts:
        n *= len(p)
    if n == 0 or any(len(s.encode()) > 255 for p in parts for s in p[:1]):
        return
    # small products: sometimes; big ones: always
    if n < 1e5 and random.random() > 0.02:
        return
    combos = [[p[0] for p in parts], [p[-1] for p in parts]] + [[random.choice(p) for p in parts] for _ in range(3)]
    for c in combos:
        if all(len(s.encode()) <= 255 for s in c):
            s = ''.join(c)
            h = murmur64(s)
            plants[h if isinstance(h, str) else '%016x' % h] = s


parts, cur, nprod = [], [], 0
with open(path, encoding='utf-8', errors='replace', newline='\n') as f:
    for line in f:
        line = line.rstrip('\n').rstrip('\r')
        if line == '\x01':
            parts.append(cur)
            cur = []
        elif line == '\x02':
            if cur:
                parts.append(cur)
            if parts:
                pick(parts)
                nprod += 1
            parts, cur = [], []
        else:
            cur.append('' if line == '<empty>' else line)
if cur:
    parts.append(cur)
if parts:
    pick(parts)
    nprod += 1
tag = os.path.basename(path)
tg = os.path.join(os.environ.get('TEMP', '.'), 'bc_targets_%s.tsv' % tag)
out = os.path.join(os.environ.get('TEMP', '.'), 'bc_out_%s.tsv' % tag)
with open(tg, 'w', newline='\n') as f:
    for line in open(paths.TARGETS):
        f.write(line)
    for h in plants:
        f.write('plant\t64\t%s\n' % h)
if os.path.exists(out):
    os.remove(out)
r = subprocess.run([os.path.join(G, 'gpuq.exe'), '-max-min', '6', exe, '-batch', tg, out, path], capture_output=True, text=True)
print((r.stdout.strip().splitlines() or ['(no output)'])[-1])
if r.returncode:
    print('exit', r.returncode, r.stderr[-600:])
got = {}
if os.path.exists(out):
    for line in open(out, encoding='utf-8', errors='replace'):
        p = line.rstrip('\n').split('\t')
        if len(p) >= 3:
            got[p[1]] = p[2]
miss = [h for h in plants if h not in got]
print('%s: %d products, %d plants, %d found, %d MISSING, %d other hits' % (
    tag, nprod, len(plants), len(plants) - len(miss), len(miss), len([h for h in got if h not in plants])))
for h in miss[:10]:
    print('   missing', h, plants[h][:160])
