"""One token inserted into, or swapped in, a named leaf (GPU only: `big`).

An unnamed resource is very often a named sibling with ONE word added, removed-and-replaced, appended or put in
front, in the sibling's own folder or in the folder of another resource kind beside it (materials / textures /
material_strips ...). Examples:
  .../cutscene_destroyer/textures/body_front_trim_mask        (insert `trim` before a known tail)
  .../habs/containers/materials/crate_tarp_rope_01            (insert `rope`)
  .../m_rift_coral_blue_02_05_billboard                       (insert `blue` in the middle)
  .../fac_cyborgs/abilities/cyborg_dog_alert_flash            (swap one word)

A candidate is head + word + tail (three gpuprod parts):
  head = `<dir>/<leaf tokens[:i]>_`  for every named leaf and every token boundary i (also the bare `<dir>/`),
         in the leaf's own dir and in its kind-mirror dirs
  word = a token of the index, or a dictionary word
  tail = `` or `_<last 1..MAXTAIL tokens of some named leaf>` (global list, not tied to the head: gpuprod parts are
         independent, and the common tails are texture endings, numbers and variant words anyway)
With i and the tail chosen right this is an insert (tail = the leaf's own rest), a swap (tail = the rest minus one
token), an append (tail empty) or a prefix word (head = `<dir>/`).

Two jobs: index tokens + google10k with the common tails; the big dictionary with only the most common tails.
gpuloop slices, resumes and later re-runs only the lines that are new, so the first run is the expensive one
(~2e13 and ~6e12 candidates, about two minutes of GPU together).

Three more jobs, each its own product so gpuloop's only-new-lines rerun applies:
  tokenedit_empty     heads x {'', '_'} x job-1 tails: repeated-underscore typos (dunewalker__torso_nac,
                      frv_wheels___array; the dictionary and index words never hold '' or '_')
  tokenedit_numunit   heads x number+unit tokens and plain numbers x job-1 tails (add_variation_10mps_1,
                      oasis_vista_6km_01: no word list holds `10mps`, and index digit tokens are left out of job 1)
  tokenedit_transplant  every known content folder x every known two-segment tail `seg/leaf` (a subfolder + leaf
                      seen under one parent, put under another: .../material_strips/standard/kits/m_medic_kits_standard)

Same-sibling jobs. The jobs above pair every head with a GLOBAL tail list: at most MAXTAIL tokens,
ending at least TAIL_MIN named leaves (job 1) or one of the top TAILS_DICT tails (dictionary). A name that is ONE
named sibling with one word inserted or swapped, but whose sibling rest is long or one-off, is out of reach:
ambient_ + paper + _air_falling (rest ends one leaf), oil_ + organic + _squirt_looping_large_01 (4 tokens),
halo + _01_additive_quarter, cyborg_aa_turret_rear_emissive, dictionary words before a mid-frequency rest
(cutscene_shiphub_ + departed + _idle_01, distortion_ + panning + _01_large, ranged_ + limping + _idle).
Here head and tail come from the SAME known leaf, so no limit on the tail is needed: for each named leaf and each
pair of cut points i <= j, head = `<dir>/<leaf tokens[:i]>_` and tail = `_<leaf tokens[j:]>` (insert when i == j,
one or more tokens replaced when i < j). Pairs whose tail is already in the global list of that word job are left
out (the jobs above run them). gpuprod parts are independent lists, so the pairs are grouped: every leaf's dir goes
to bucket crc32(dir) % G (stable: a new name changes only its own bucket's part files), and each bucket is one
product (bucket heads x words x bucket tails). That adds cross pairs between the leaves of a bucket, which within a
folder is the sibling-solve shape (head of one sibling, rest of another). Leaves that are bare numbers
(content/audio/<wwise id>) are left out.
  tokenedit_ss_index_bNN    SS_G1 buckets, heads in own + kind-mirror dirs, tails not in job 1's list, x job-1 words
  tokenedit_ss_numunit_bNN  the same parts x number+unit words, plain numbers, '' and '_'
  tokenedit_ss_dict_bNN     SS_G2 buckets, own dir only, tails of 1..MAXTAIL tokens not in the top-60 list, x the
                            dictionary words of 4..12 letters (the full dictionary or mirror dirs cost 3e13+)
"""
import collections
import os
import re
import sys
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import WORK, load_known  # noqa: E402
import paths  # noqa: E402

PARTS = os.path.join(WORK, 'patterns', 'tokenedit', 'parts')
WORDLISTS = os.path.join(WORK, 'wordlists')
# Measured by holding out 1,415 names and rebuilding them from the rest of the index:
# (MAXTAIL, TAIL_MIN) = (2, 3): 5.8e12 candidates, 120 names; (3, 2): 2.0e13, 142; (2, 1): 2.8e13, 147.
MAXTAIL = 3          # tokens in a tail
TAIL_MIN = 2         # a tail must end at least this many named leaves (job 1)
TAILS_DICT = 60      # job 2 keeps only this many of the most common tails
KINDS = ['materials', 'material', 'textures', 'texture', 'material_strips', 'material_strip', 'strips']
MIRROR = {
    'materials': ('textures', 'material_strips'),
    'material': ('texture', 'material_strip'),
    'textures': ('materials', 'material_strips'),
    'texture': ('material', 'material_strip'),
    'material_strips': ('materials', 'textures'),
    'material_strip': ('material', 'texture'),
    'strips': ('materials', 'textures'),
}


def usable(path):
    """Paths the rule edits: lowercase content paths. Animation folders are included: animations.py R1 edits one
    token with a small alphabet (SM tokens + top 300) and its global-vocabulary `slots` step is a manual tool, so this
    rule is the global one-token edit for animations too (+4% heads; in the hold-out test it rebuilt 64 of 247
    animation names in one pass)."""
    return path.startswith('content/') and re.fullmatch(r'[a-z0-9_/]+', path) is not None


def mirror_dirs(d):
    """The dir itself plus the dirs of the other resource kinds beside it (the kind folder may sit one level up:
    `<x>/materials/<sub>`)."""
    out = [d]
    segs = d.split('/')
    for k in (1, 2):
        if len(segs) > k and segs[-k] in MIRROR:
            for m in MIRROR[segs[-k]]:
                out.append('/'.join(segs[:-k] + [m] + segs[len(segs) - k + 1:]))
            break
    return out


def build(names):
    """-> (heads, tokens Counter, tails Counter) for an iterable of known paths."""
    heads, tok, tails = set(), collections.Counter(), collections.Counter()
    for p in names:
        if not usable(p):
            continue
        d, _, leaf = p.rpartition('/')
        t = leaf.split('_')
        for w in set(t):
            tok[w] += 1
        dirs = mirror_dirs(d)
        for i in range(len(t) + 1):
            h = ''.join(x + '_' for x in t[:i])
            for dd in dirs:
                heads.add(dd + '/' + h)
        for k in range(1, MAXTAIL + 1):
            if len(t) > k:
                tails['_' + '_'.join(t[-k:])] += 1
    return heads, tok, tails


def wordlist(name, min_len=2):
    p = os.path.join(WORDLISTS, name)
    if not os.path.exists(p):
        return
    with open(p, encoding='utf-8', errors='replace') as f:
        for line in f:
            w = line.strip().lower()
            if len(w) >= min_len and w.isascii() and w.isalpha():
                yield w


def parts(names):
    """-> (heads list, job-1 words, job-1 tails, job-2 words, job-2 tails), all sorted lists."""
    heads, tok, tails = build(names)
    words1 = {w for w, c in tok.items() if c >= 2 and w and not w.isdigit()}
    words1.update(wordlist('google10k.txt'))   # optional: scripts/fetch_wordlists.py does not fetch it (see hr_words in animations.py)
    tails1 = [''] + sorted(t for t, c in tails.items() if c >= TAIL_MIN)
    words2 = sorted(set(wordlist('words_alpha.txt')) - words1)
    tails2 = [''] + sorted(t for t, _ in tails.most_common(TAILS_DICT))
    return sorted(heads), sorted(words1), tails1, words2, tails2


EMPTY_WORDS = ['', '_']   # head ends in `_`, tail starts with `_`: '' -> `a__b`, '_' -> `a___b`
NUMS = [str(i) for i in range(129)] + ['%02d' % i for i in range(10)]
UNITS = ['m', 'mps', 'km', 'ga', 'mm', 'g', 'kg', 'cm', 's', 'ms', 'x', 'k', 'h']


def numunit_words(skip=()):
    """Plain numbers (0..128, 00..09) and number+unit tokens (10mps, 6km, 20km, 4ga, ...) for the word slot, minus
    the words job 1 already tries."""
    return sorted(({n + u for n in NUMS for u in UNITS} | set(NUMS)) - set(skip))


def transplant(names):
    """-> (folders, tails): every folder of a usable known name (with a trailing `/`, from depth 2), and every
    two-segment tail `seg/leaf` of a known name at least 4 segments deep."""
    dirs, tails = set(), set()
    for p in names:
        if not usable(p):
            continue
        s = p.split('/')
        for i in range(2, len(s)):
            dirs.add('/'.join(s[:i]) + '/')
        if len(s) >= 4:
            tails.add(s[-2] + '/' + s[-1])
    return sorted(dirs), sorted(tails)


SS_G1 = 16      # buckets of the index / number+unit same-sibling jobs (1.6e12 / 2.7e11 candidates in all)
SS_G2 = 64      # buckets of the dictionary same-sibling job (~1e13 in all)


def ss_bucket(d, g):
    return zlib.crc32(d.encode('utf-8')) % g


def same_sibling(names, skip, g, mirrors=True, maxtail=None):
    """Same-sibling pairs grouped in g buckets -> {bucket: (heads set, tails set)}. For every usable named leaf (not
    a bare number) and every cut j whose tail `_<tokens[j:]>` is not in `skip` (and has at most `maxtail` tokens),
    the heads `<dir>/<tokens[:i]>_` for i <= j (in the leaf's dir, plus its kind-mirror dirs with `mirrors`)."""
    out = collections.defaultdict(lambda: (set(), set()))
    for p in names:
        if not usable(p):
            continue
        d, _, leaf = p.rpartition('/')
        if leaf.isdigit():
            continue
        t = leaf.split('_')
        tails, jmax = [], -1
        for j in range(len(t)):
            if maxtail and len(t) - j > maxtail:
                continue
            tail = '_' + '_'.join(t[j:])
            if tail not in skip:
                tails.append(tail)
                jmax = max(jmax, j)
        if not tails:
            continue
        hs, ts = out[ss_bucket(d, g)]
        ts.update(tails)
        dirs = mirror_dirs(d) if mirrors else [d]
        for i in range(jmax + 1):
            h = ''.join(x + '_' for x in t[:i])
            for dd in dirs:
                hs.add(dd + '/' + h)
    return out


def ss_words(words1, words2):
    """-> (number+unit job words, dictionary job words) of the same-sibling jobs."""
    return numunit_words(words1) + EMPTY_WORDS, [w for w in words2 if 4 <= len(w) <= 12]


def write(name, lines, where=None):
    p = os.path.join(where or PARTS, name)
    with open(p, 'w', encoding='utf-8', newline='\n') as f:
        for x in lines:
            f.write((x or '<empty>') + '\n')
    return p


def gen():
    """Nothing cheap enough for the CPU stream: the whole rule is a product."""


def big(out=None):
    """Write the part files (into `out` if given, else PARTS) and print the product lines for gpuloop."""
    parts_dir = out or PARTS
    n64, _ = load_known()
    os.makedirs(parts_dir, exist_ok=True)
    wr = lambda name, lines: write(name, lines, parts_dir)
    heads, words1, tails1, words2, tails2 = parts(n64.values())
    h = wr('te_heads.txt', heads)
    w1, t1 = wr('te_words_index.txt', words1), wr('te_tails.txt', tails1)
    w2, t2 = wr('te_words_dict.txt', words2), wr('te_tails_top.txt', tails2)
    nh, tg = paths.NAMEHASH, paths.TARGETS
    q = lambda *xs: ' '.join('"%s"' % x for x in xs)
    print('# tokenedit_index: %d heads x %d words x %d tails = %.2e' % (
        len(heads), len(words1), len(tails1), len(heads) * len(words1) * len(tails1)))
    print(q(nh) + ' product ' + q(tg, os.path.join(parts_dir, 'te_index.tsv')) + ' 8 ' + q(h, w1, t1))
    if words2:
        print('# tokenedit_dict: %d heads x %d words x %d tails = %.2e' % (
            len(heads), len(words2), len(tails2), len(heads) * len(words2) * len(tails2)))
        print(q(nh) + ' product ' + q(tg, os.path.join(parts_dir, 'te_dict.tsv')) + ' 8 ' + q(h, w2, t2))
    # empty / underscore word, number+unit words, folder x seg/leaf transplant
    we = wr('te_words_empty.txt', EMPTY_WORDS)
    print('# tokenedit_empty: %d heads x %d words x %d tails = %.2e' % (
        len(heads), len(EMPTY_WORDS), len(tails1), len(heads) * len(EMPTY_WORDS) * len(tails1)))
    print(q(nh) + ' product ' + q(tg, os.path.join(parts_dir, 'te_empty.tsv')) + ' 8 ' + q(h, we, t1))
    nu = numunit_words(words1)
    wn = wr('te_words_numunit.txt', nu)
    print('# tokenedit_numunit: %d heads x %d words x %d tails = %.2e' % (
        len(heads), len(nu), len(tails1), len(heads) * len(nu) * len(tails1)))
    print(q(nh) + ' product ' + q(tg, os.path.join(parts_dir, 'te_numunit.tsv')) + ' 8 ' + q(h, wn, t1))
    dirs, segtails = transplant(n64.values())
    fd, ft = wr('te_tp_dirs.txt', dirs), wr('te_tp_tails.txt', segtails)
    print('# tokenedit_transplant: %d folders x %d seg/leaf tails = %.2e' % (
        len(dirs), len(segtails), len(dirs) * len(segtails)))
    print(q(nh) + ' product ' + q(tg, os.path.join(parts_dir, 'te_transplant.tsv')) + ' 8 ' + q(fd, ft))
    # same-sibling jobs, one product per bucket (see the module docstring)
    ssn, ssd = ss_words(words1, words2)
    wsn, wsd = wr('te_ss_words_numunit.txt', ssn), wr('te_ss_words_dict.txt', ssd)
    tot = collections.Counter()
    jobs = []
    for b, (hs, ts) in sorted(same_sibling(n64.values(), set(tails1), SS_G1).items()):
        fh, ft = wr('te_ss1_heads_%02d.txt' % b, sorted(hs)), wr('te_ss1_tails_%02d.txt' % b, sorted(ts))
        jobs.append(('tokenedit_ss_index_b%02d' % b, len(hs), len(words1), len(ts), fh, w1, ft))
        jobs.append(('tokenedit_ss_numunit_b%02d' % b, len(hs), len(ssn), len(ts), fh, wsn, ft))
    for b, (hs, ts) in sorted(same_sibling(n64.values(), set(tails2), SS_G2, mirrors=False,
                                           maxtail=MAXTAIL).items()):
        fh, ft = wr('te_ss2_heads_%02d.txt' % b, sorted(hs)), wr('te_ss2_tails_%02d.txt' % b, sorted(ts))
        jobs.append(('tokenedit_ss_dict_b%02d' % b, len(hs), len(ssd), len(ts), fh, wsd, ft))
    for label, nh_, nw, nt, fh, fw, ft in jobs:
        tot[label.rsplit('_', 1)[0]] += nh_ * nw * nt
        print('# %s: %d heads x %d words x %d tails = %.2e' % (label, nh_, nw, nt, nh_ * nw * nt))
        print(q(nh) + ' product ' + q(tg, os.path.join(parts_dir, label[len('tokenedit_'):] + '.tsv')) + ' 8 '
              + q(fh, fw, ft))
    for k, v in sorted(tot.items()):
        sys.stderr.write('tokenedit: %s jobs %.2e candidates in all\n' % (k, v))


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'gen'
    if cmd == 'big':
        big(sys.argv[2] if len(sys.argv) > 2 else None)
    else:
        {'gen': gen}[cmd]()
