#!/usr/bin/env python3
"""The hash functions of Stingray names, and lookups in the public name lists of the selected game.

Hash functions:
  * murmur64  - MurmurHash64A, seed 0. Stingray resource *names* and *types*.
  * thin32    - upper 32 bits of murmur64 ("thin hash"; bones, materials, many tags).
  * fnv1_32   - FNV-1 32 of the lowercase name. Wwise short ids.
  * dlsum     - djb2 minus 5381, 32-bit. Data-library (LDLD / typelib) *type* names.

Usage examples:
  python loop/hashlookup.py hash content/fac_bugs/cha_warrior_big/cha_warrior_big_tier2
  python loop/hashlookup.py find 0xf79cd8bb654397df
  python loop/hashlookup.py find df974365bbd89cf7 --le   # little-endian hex, as in a hex view of a file
  python loop/hashlookup.py grep warrior_big            # substring search over known names
  python loop/hashlookup.py dlsum BehaviorComponentData

find and grep search the repo's names (games/<game>/names/index.tsv) and the public lists
(work/<game>/public/name-hashes.tsv, which scripts/fetch_public_names.py builds), and say which file matched. No game
files are touched.
"""
import argparse
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402

ROOT = Path(paths.ROOT)
OUT = Path(paths.PUBLIC_NAMES)

MASK = (1 << 64) - 1
MIX = 0xC6A4A7935BD1E995


def murmur64(name: str, seed: int = 0) -> int:
    data = name.encode('utf-8')
    value = (seed ^ (len(data) * MIX)) & MASK
    end = len(data) // 8 * 8
    for (word,) in struct.iter_unpack('<Q', data[:end]):
        word = word * MIX & MASK
        word ^= word >> 47
        value = (value ^ (word * MIX & MASK)) * MIX & MASK
    if data[end:]:
        value = (value ^ int.from_bytes(data[end:], 'little')) * MIX & MASK
    value ^= value >> 47
    value = value * MIX & MASK
    return value ^ (value >> 47)


def thin32(name: str) -> int:
    return murmur64(name) >> 32


def fnv1_32(name: str) -> int:
    """Wwise short ids: FNV-1 32 of the lowercase name."""
    h = 0x811c9dc5
    for b in name.lower().encode('utf-8'):
        h = ((h * 0x01000193) & 0xFFFFFFFF) ^ b
    return h


def dlsum(name: str) -> int:
    r = 5381
    for b in name.encode('utf-8'):
        r = (r * 33 + b) & 0xFFFFFFFF
    return (r - 5381) & 0xFFFFFFFF


INDEX = Path(paths.CRACKED)


def rel(p: Path) -> str:
    try:
        return p.relative_to(ROOT).as_posix()
    except ValueError:
        return str(p)


def load():
    """(kind, hash hex, name, source, where) of the repo's index (games/<id>/names/index.tsv) and the public lists
    (work/<id>/public/name-hashes.tsv); `where` names the file. Either may be missing, not both."""
    have = [p for p in (INDEX, OUT) if p.exists()]
    if not have:
        sys.exit(f'no {rel(INDEX)} and no {rel(OUT)}: run python scripts/fetch_public_names.py --game {paths.GAME}')
    if not OUT.exists():
        print(f'(no public lists: {rel(OUT)} is missing, run python scripts/fetch_public_names.py --game {paths.GAME};'
              f' searching {rel(INDEX)} only)', file=sys.stderr)
    for p in have:
        where = 'index' if p == INDEX else 'public'
        with open(p, encoding='utf-8', errors='replace') as f:
            for line in f:
                if line.startswith('#'):
                    continue
                parts = line.rstrip('\n').split('\t')
                if len(parts) >= 3 and parts[0] in ('murmur64', 'thin32'):
                    yield parts[0], parts[1], parts[2], parts[3] if len(parts) > 3 else '', where


def matches(pred):
    """[(kind, hash, name, [(where, source)])] of the entries pred(kind, hash, name) accepts, one per (kind, hash,
    name), with every file that has it."""
    found = {}
    for kind, h, name, src, where in load():
        if pred(kind, h, name):
            found.setdefault((kind, h, name), []).append((where, src))
    return [(k, h, n, w) for (k, h, n), w in found.items()]


def label(w):
    """'games/<id>/names/index.tsv: <source>; public lists: <source>' for the files of one entry."""
    names = {'index': rel(INDEX), 'public': 'public lists'}
    return '; '.join(f'{names[where]}: {src}' if src else names[where] for where, src in w)


def normalize(text: str, little_endian: bool) -> str:
    text = text.lower().removeprefix('0x')
    if little_endian:
        text = bytes.fromhex(text)[::-1].hex()
    return text


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('hash'); p.add_argument('names', nargs='+')
    p = sub.add_parser('dlsum'); p.add_argument('names', nargs='+')
    p = sub.add_parser('find'); p.add_argument('hashes', nargs='+'); p.add_argument('--le', action='store_true',
        help='input is little-endian byte order as seen in a hex view')
    p = sub.add_parser('grep'); p.add_argument('text'); p.add_argument('--limit', type=int, default=50)
    args = ap.parse_args()

    if args.cmd == 'hash':
        for n in args.names:
            h = murmur64(n)
            le = h.to_bytes(8, 'little').hex()
            print(f'{n}\n  murmur64 0x{h:016x}  (LE bytes {le})\n  thin32   0x{h >> 32:08x}\n  dlsum    0x{dlsum(n):08x}')
    elif args.cmd == 'dlsum':
        for n in args.names:
            print(f'0x{dlsum(n):08x}  {n}')
    elif args.cmd == 'find':
        wanted = {normalize(h, args.le) for h in args.hashes}
        hits = matches(lambda kind, h, name: h in wanted)
        for kind, h, name, w in hits:
            print(f'{kind:9} 0x{h}  {name}  [{label(w)}]')
        if not hits:
            print(f'no match in {rel(INDEX)} or the public name lists (unknown / uncracked name)')
            sys.exit(1)
    elif args.cmd == 'grep':
        text = args.text.lower()
        hits = matches(lambda kind, h, name: kind != 'thin32' and text in name.lower())
        for kind, h, name, w in hits[:args.limit]:
            print(f'{kind:9} 0x{h}  {name}  [{label(w)}]')
        if len(hits) > args.limit:
            print(f'... {len(hits) - args.limit} more (use --limit)')


if __name__ == '__main__':
    main()
