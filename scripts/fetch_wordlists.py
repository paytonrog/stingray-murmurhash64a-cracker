#!/usr/bin/env python3
"""Fetch the public word lists (not re-hosted here) and build the search dictionaries in work/<game>/wordlists/:

  python scripts/fetch_wordlists.py [--game <id>]

Downloads
  words_alpha.txt   English words, dwyl/english-words (Unlicense)
  colornames.csv    ~32k colour names with hex, meodai/color-names (MIT)
  xkcd_rgb.txt      954 colour-survey names with hex, xkcd.com/color/rgb.txt (CC0)
Builds
  D2.txt   dictionary: English words (2-12 letters) + alphabetic tokens of every known name + single colour words
  CN.txt   every colour name as ONE token, joined with '_' and fused (burnt_sienna, burntsienna)

Why: names we can't find usually use words no known name contains (e.g. ultramarine or pristine in
mat_lut_pattern_helldiver_blue_ultramarine_02: no list built from known names has them, a plain dictionary does).
Use D2 / CN as gpuprod parts (exact 64-bit, no junk); see docs/TOOLS.md.
"""
import argparse
import csv
import os
import re
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'loop'))
import paths  # noqa: E402

OUT = os.path.join(paths.WORK, 'wordlists')
SRC = {
    'words_alpha.txt': 'https://raw.githubusercontent.com/dwyl/english-words/master/words_alpha.txt',
    'colornames.csv': 'https://raw.githubusercontent.com/meodai/color-names/main/src/colornames.csv',
    'xkcd_rgb.txt': 'https://xkcd.com/color/rgb.txt',
}


def fetch():
    os.makedirs(OUT, exist_ok=True)
    for fn, url in SRC.items():
        p = os.path.join(OUT, fn)
        if os.path.exists(p) and os.path.getsize(p) > 0:
            continue
        print('fetching', url)
        req = urllib.request.Request(url, headers={'User-Agent': 'stingray-murmurhash64a-cracker'})
        with urllib.request.urlopen(req, timeout=120) as r, open(p, 'wb') as f:
            f.write(r.read())


def known_names():
    out = []
    for p in (paths.CRACKED, paths.PUBLIC_NAMES):
        if os.path.exists(p):
            for line in open(p, encoding='utf-8', errors='replace'):
                q = line.rstrip('\n').split('\t')
                if len(q) >= 3 and not line.startswith('#'):
                    out.append(q[2])
    return out


def build():
    D = set()
    for line in open(os.path.join(OUT, 'words_alpha.txt'), encoding='utf-8', errors='ignore'):
        w = line.strip().lower()
        if 2 <= len(w) <= 12 and w.isalpha():
            D.add(w)
    for n in known_names():
        for t in re.split(r'[^a-z]+', n.lower()):
            if 2 <= len(t) <= 14:
                D.add(t)
    names = set()
    with open(os.path.join(OUT, 'colornames.csv'), encoding='utf-8', errors='ignore') as f:
        for row in csv.reader(f):
            if row and row[0] != 'name':
                names.add(row[0])
    for line in open(os.path.join(OUT, 'xkcd_rgb.txt'), encoding='utf-8', errors='ignore'):
        if not line.startswith('#') and '\t' in line:
            names.add(line.split('\t')[0])
    CN = set()
    for n in names:
        t = [x for x in re.split(r'[^a-z0-9]+', n.lower()) if x]
        if not t or len(t) > 4:
            continue
        D.update(x for x in t if x.isalpha() and len(x) >= 2)
        for s in ('_'.join(t), ''.join(t)):
            if 2 <= len(s) <= 24:
                CN.add(s)
    open(os.path.join(OUT, 'D2.txt'), 'w', newline='\n').write('\n'.join(sorted(D)) + '\n')
    open(os.path.join(OUT, 'CN.txt'), 'w', newline='\n').write('\n'.join(sorted(CN)) + '\n')
    print('D2.txt %d words, CN.txt %d colour-name tokens (from %d colour names) in %s' % (len(D), len(CN), len(names), OUT))


def main():
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    fetch()
    build()


if __name__ == '__main__':
    main()
