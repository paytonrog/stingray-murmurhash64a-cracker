#!/usr/bin/env python3
"""Download the community's public name lists for the selected game and build the name dictionary the rules use.

  python scripts/fetch_public_names.py [--game <id>]            # pinned commits (reproducible)
  python scripts/fetch_public_names.py [--game <id>] --latest   # each repo's default branch instead

The lists to fetch are in games/<id>/sources.json:

  {"repos":      {"<owner>/<repo>": {"host": "github" | "gitlab", "pinned": "<commit>", "branch": "<branch>"}},
   "name_files": [["<owner>/<repo>", "<path>"], ...],     one name per line ('//' and '#' comments)
   "pair_files": [...],                                   "<hash> <name>" or "<name> <hash>" lines: the name is kept
   "dl_files":   [...],                                   data-library type names (hd2 only; hash kind dlsum)
   "tree_files": [["<owner>/<repo>", "<folder>", ".go"]]} every file of a folder with that ending (downloaded only)

Downloads into work/<id>/public/<repo>/... (gitignored; nothing is re-hosted here) and writes
work/<id>/public/name-hashes.tsv:  kind<TAB>hash<TAB>name<TAB>source   with kind murmur64 / thin32 / dlsum.
Every hash is recomputed from the name, so the lists' own hashes never matter. Our own recovered names
(games/<id>/names/) are separate; the rules read both. Credit for the lists goes to their authors: see each repo.
"""
import argparse
import json
import os
import re
import sys
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'loop'))
import paths  # noqa: E402
from hashlookup import murmur64, dlsum  # noqa: E402

OUT_DIR = paths.PUBLIC
AGENT = {'User-Agent': 'stingray-murmurhash64a-cracker'}
_NUMBER = re.compile(r'(0x)?[0-9a-fA-F]{8,16}|[0-9]{6,20}')


def raw_url(repo, info, ref, path):
    if info.get('host', 'github') == 'gitlab':
        return 'https://gitlab.com/%s/-/raw/%s/%s' % (repo, ref, path)
    return 'https://raw.githubusercontent.com/%s/%s/%s' % (repo, ref, path)


def tree(repo, info, ref, folder):
    """Paths of the files in a repo folder."""
    if info.get('host', 'github') == 'gitlab':
        api = 'https://gitlab.com/api/v4/projects/%s/repository/tree?path=%s&ref=%s&per_page=100' % (
            urllib.parse.quote(repo, safe=''), urllib.parse.quote(folder), ref)
        return [e['path'] for e in json.load(urllib.request.urlopen(urllib.request.Request(api, headers=AGENT), timeout=60))
                if e.get('type') == 'blob']
    api = 'https://api.github.com/repos/%s/contents/%s?ref=%s' % (repo, folder, ref)
    return [e['path'] for e in json.load(urllib.request.urlopen(urllib.request.Request(api, headers=AGENT), timeout=60))
            if e.get('type') == 'file']


def fetch(repos, repo, path, latest):
    info = repos[repo]
    ref = info['branch'] if latest or not info.get('pinned') else info['pinned']
    local = os.path.join(OUT_DIR, repo.replace('/', '__'), path.replace('/', os.sep))
    os.makedirs(os.path.dirname(local), exist_ok=True)
    url = raw_url(repo, info, ref, path)
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=AGENT), timeout=120) as r, open(local, 'wb') as f:
            f.write(r.read())
    except Exception as e:  # keep going: one missing list shouldn't stop the rest
        print('  failed: %s (%s)' % (url, e), file=sys.stderr)
        return None
    print('  %s  %s' % (repo, path))
    return local


def names_of(path):
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            s = line.strip()
            if s and not s.startswith(('//', '#')):
                yield s


def pair_names_of(path):
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            parts = line.split()
            names = [x for x in parts if not _NUMBER.fullmatch(x)]
            if len(parts) == 2 and len(names) == 1:
                yield names[0]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--latest', action='store_true', help="each repo's default branch instead of the pinned commit")
    a = ap.parse_args()
    src_path = os.path.join(paths.GAME_DIR, 'sources.json')
    if not os.path.isfile(src_path):
        sys.exit('no %s: this game has no public lists configured' % os.path.relpath(src_path, ROOT))
    S = json.load(open(src_path, encoding='utf-8'))
    repos = S['repos']
    print('%s: downloading public name lists (%s) ...' % (paths.GAME, 'latest' if a.latest else 'pinned commits'))
    out_path = paths.PUBLIC_NAMES
    seen, rows = set(), 0
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(out_path, 'w', encoding='utf-8', newline='\n') as out:
        out.write('# kind\thash\tname\tsource  (built by scripts/fetch_public_names.py)\n')
        for files, reader in ((S.get('name_files', []), names_of), (S.get('pair_files', []), pair_names_of)):
            for repo, path in files:
                local = fetch(repos, repo, path, a.latest)
                if not local:
                    continue
                src = '%s:%s' % (repo, path)
                for name in reader(local):
                    if name in seen or '\t' in name:
                        continue
                    seen.add(name)
                    h = murmur64(name)
                    out.write('murmur64\t%016x\t%s\t%s\n' % (h, name, src))
                    out.write('thin32\t%08x\t%s\t%s\n' % (h >> 32, name, src))
                    rows += 2
        for repo, path in S.get('dl_files', []):
            local = fetch(repos, repo, path, a.latest)
            if local:
                for name in set(names_of(local)):
                    out.write('dlsum\t%08x\t%s\t%s:%s\n' % (dlsum(name), name, repo, path))
                    rows += 1
    print('wrote %d rows (%d names) to %s' % (rows, len(seen), os.path.relpath(out_path, ROOT)))

    # whole folders that other steps read (hd2: filediver's data-library structs, whose json tags name the fields
    # the game's own typelib has stripped)
    for repo, folder, ending in S.get('tree_files', []):
        info = repos[repo]
        ref = info['branch'] if a.latest or not info.get('pinned') else info['pinned']
        try:
            files = [p for p in tree(repo, info, ref, folder) if p.endswith(ending)]
        except Exception as e:
            print('  failed to list %s/%s (%s)' % (repo, folder, e), file=sys.stderr)
            files = []
        got = sum(1 for p in files if fetch(repos, repo, p, a.latest))
        print('%s %s: %d of %d files' % (repo, folder, got, len(files)))


if __name__ == '__main__':
    main()
