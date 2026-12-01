#!/usr/bin/env python3
"""Record cache: the data library's entities and settings tables as flat records, for the name rules.

    python games/hd2/datalib_records.py            # build / refresh
    python games/hd2/datalib_records.py --list     # the data libraries found

Writes work/hd2/datalib-records/cache/<build>.<data digest>.<decoder digest>.json.gz:

    {record id: {flat field: value}}

Record ids: `e:<entity path or 0x hash>` for an entity (all its components merged, fields as `Component.field`),
`<table>:<type>` for a settings table row (projectile, damage, explosion, arc, beam, status, stratagem) and
`passive:<bonus>` for armor passives. Hash-valued fields hold the resource name when it is known and `0x<hash>` when
it is not; those unresolved hashes are search targets, and the readable fields next to them are vocabulary.

The current build's data library is work/hd2/datalib (unpacked from games/hd2/data by extract.py). Data libraries of
other builds are optional: put each in work/hd2/old-datalibs/old-datalib/<build>/ and it gets a cache of its own.
A cache file is rebuilt only when the data library or the decoder's name book changes.
"""
import os as _os, sys as _sys  # noqa: E401
_d = _os.path.dirname(_os.path.abspath(__file__))
while not _os.path.isfile(_os.path.join(_d, 'loop', 'paths.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'loop'))
import paths  # noqa: E402
import argparse  # noqa: E402
import gzip  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import struct  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import datalib_decode as dd  # noqa: E402

CACHE = Path(paths.RECORD_CACHE)
CACHE_VERSION = 4
ENGLISH = 0x03f97b57  # language hash of the en-us .strings resources

TABLE_FILES = ['generated_projectile_settings', 'generated_damage_settings', 'generated_explosion_settings',
               'generated_arc_settings', 'generated_beam_settings', 'generated_status_effect_settings',
               'generated_stratagem_settings', 'generated_customization_passive_bonuses']
FILES = ['generated_entities'] + TABLE_FILES
TABLE_NAME = {'ProjectileSettings': 'projectile', 'DamageSettings': 'damage', 'ExplosionSettings': 'explosion',
              'ArcSettings': 'arc', 'BeamSettings': 'beam', 'StatusEffectSettings': 'status',
              'StatusEffectTemplates': 'status_template', 'StratagemSettings': 'stratagem'}
LONG_LIST = 32


def flatten(x, p, out):
    if isinstance(x, dict):
        for k, v in x.items():
            flatten(v, '%s.%s' % (p, k) if p else k, out)
    elif isinstance(x, list):
        if len(x) > LONG_LIST and all(not isinstance(v, (dict, list)) for v in x):
            out[p] = 'list(%d) %s' % (len(x), hashlib.blake2b(json.dumps(x).encode(), digest_size=4).hexdigest())
            return
        for i, v in enumerate(x):
            flatten(v, '%s[%d]' % (p, i), out)
        if not x:
            out[p] = []
    else:
        out[p] = x


def extract(decoded):
    """{record id: {flat field: value}}; an entity's record merges all its components ('Component.field')."""
    items = {}
    for stem, recs in decoded.items():
        if stem == 'generated_entities':
            for r in recs:
                v = r['value']
                if not isinstance(v, dict) or '@entities' not in v:
                    continue
                comp = r['type'][:-len('ComponentData')] if r['type'].endswith('ComponentData') else r['type']
                for ent, rec in v['@entities'].items():
                    ent = ent.split('#')[0]
                    flatten(rec, comp, items.setdefault('e:' + ent, {}))
            continue
        for r in recs:
            v = r['value']
            if r['type'] == 'HelldiverCustomizationPassiveBonusSettings' and isinstance(v, dict):
                flatten({k: x for k, x in v.items() if k != 'passive_bonus'}, '',
                        items.setdefault('passive:%s' % v.get('passive_bonus'), {}))
                continue
            t = TABLE_NAME.get(r['type'])
            if not t or not isinstance(v, dict) or not isinstance(v.get('items'), list):
                continue
            key = 'id' if t == 'stratagem' else 'type'
            for it in v['items']:
                if isinstance(it, dict) and key in it:
                    flatten({k: x for k, x in it.items() if k != key}, '', items.setdefault('%s:%s' % (t, it[key]), {}))
    return items


def load_strings(snapshot: Path):
    """{string id: English text} from the .strings resources kept in the build snapshot."""
    out = {}
    with gzip.open(snapshot / 'resources.tsv.gz', 'rt') as f:
        for line in f:
            p = line.split('\t')
            if p[0] != '0d972bab10b40fd3':
                continue
            c = snapshot / 'content' / p[2][:2] / (p[2] + '.gz')
            if not c.exists():
                continue
            b = gzip.open(c).read()
            if len(b) < 16:
                continue
            _, _, n, lang = struct.unpack_from('<IIII', b, 0)
            if lang != ENGLISH:
                continue
            ids = struct.unpack_from('<%dI' % n, b, 16)
            offs = struct.unpack_from('<%dI' % n, b, 16 + 4 * n)
            for i, o in zip(ids, offs):
                out.setdefault(i, b[o:b.index(b'\0', o)].decode('utf-8', 'replace'))
    return out


def datalibs():
    """[(build, folder)]: other builds' data libraries first (if any), the current build last."""
    out = []
    old = Path(paths.OLD_DATALIBS) / 'old-datalib'
    if old.is_dir():
        for d in sorted(old.iterdir()):
            if ((d / 'dl_library.dl_typelib').exists() and (d / 'generated_entities.dl_bin').exists()
                    and d.name != paths.BUILD):
                out.append((d.name, d))
    out.append((paths.BUILD, Path(paths.DATALIB)))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--list', action='store_true')
    args = ap.parse_args()
    libs = datalibs()
    if args.list:
        for k, d in libs:
            print('%-12s %s %s' % (k, 'ok' if (d / 'generated_entities.dl_bin').exists() else 'MISSING', d))
        return
    if not (libs[-1][1] / 'dl_library.dl_typelib').exists():
        sys.exit("the current build's data library is missing: run `python games/hd2/extract.py datalib` first")
    CACHE.mkdir(parents=True, exist_ok=True)
    hashes = dd.HashNames()
    for k, d in libs:
        tl = dd.TypeLib.load(d / 'dl_library.dl_typelib')
        book = dd.with_guesses(dd.NameBook.for_typelib(tl), tl, d)
        sig = hashlib.sha1(b''.join((d / (f + '.dl_bin')).read_bytes() for f in FILES
                                    if (d / (f + '.dl_bin')).exists())).hexdigest()[:12]
        tkey = hashlib.sha1(('%d|%s|%s' % (CACHE_VERSION, tl.sha1, dd.book_tag(book))).encode()).hexdigest()[:12]
        cp = CACHE / ('%s.%s.%s.json.gz' % (k, sig, tkey))
        if cp.exists():
            print('%s: cached' % k)
            continue
        dec = dd.Decoder(tl, book, hashes)
        decoded = {}
        for f in FILES:
            p = d / (f + '.dl_bin')
            if p.exists():
                decoded[f] = dec.file(p)
        items = extract(decoded)
        for old in CACHE.glob('%s.*.json.gz' % k):
            old.unlink()
        with gzip.open(cp, 'wt', encoding='utf-8') as f:
            json.dump(items, f, separators=(',', ':'))
        print('%s: %d records' % (k, len(items)), flush=True)


if __name__ == '__main__':
    main()
