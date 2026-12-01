#!/usr/bin/env python3
"""Field decoder for the data library: generated_*.dl_bin -> named JSON, and field-level diffs between builds.

Every build's data library describes itself: dl_library.dl_typelib holds each type's members (offset, size, atom,
storage, nested type, default value), but Arrowhead strips the string table, so member names survive only as
lengths. This tool:

  1. parses the build's own typelib (current 72-byte member records, or the 2024 52-byte ones that still have names);
  2. names types, members and enum values from local sources, aligned to the stripped members by name length, kind
     and default value (see NAME SOURCES);
  3. walks every LDLD instance of a .dl_bin with the typelib (structs, inline arrays, arrays, strings, pointers,
     bitfields, enums) and writes JSON with named fields. Unnamed members are written as `unk_<offset>_l<length>`.
     Resource hashes are resolved through work/hd2/public/name-hashes.tsv; entity component tables
     (`<X>ComponentData`) are keyed by entity name;
  4. diffs two decoded builds field by field.

NAME SOURCES (each member gets the first that aligns; `names` reports coverage):
  hd   work/hd2/reference/HelldiversData/data/components/*.json   (optional: the HelldiversData project's names +
                                                                    defaults; AGPL, not shipped, bring your own copy)
  tl   work/hd2/old-datalibs/old-datalib/*/dl_library.dl_typelib  (2024 typelibs that still have their strings;
                                                                    extract.py unpacks them from games/hd2/data)
  fd   work/hd2/public/xypwn__filediver/datalibrary/*.go json tags  (only for types whose Go struct name matches)
Type names: dlsum against filediver hashes/dl_type_names.txt, games/hd2/names/dl-type-names.txt and every name above.
Enum values: old typelibs (by value, length-checked), HelldiversData enums (aligned by length).

Usage:
  python games/hd2/datalib_decode.py names --datalib work/hd2/datalib [--type StampGroup]
  python games/hd2/datalib_decode.py decode --datalib <dir> --out <dir> [--file generated_zone_data]
  python games/hd2/datalib_decode.py diff --old <datalib dir> --new <datalib dir> [--out diff.tsv]
"""
from __future__ import annotations

import argparse
import collections
import gzip
import hashlib
import json
import math
import os
import random
import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'loop'))
import paths  # noqa: E402

ROOT = Path(paths.ROOT)
HD_DIR = Path(paths.WORK) / 'reference/HelldiversData/data'   # optional (AGPL, not shipped)
OLD_TL_DIR = Path(paths.OLD_DATALIBS)   # optional: older builds' typelibs
OLD_TL_GLOB = 'old-datalib/*/dl_library.dl_typelib'
FD_REPO_CANDIDATES = [Path(paths.PUBLIC) / 'xypwn__filediver']   # hashes/, datalibrary/ from fetch_public_names.py
HASH_TSV = Path(paths.PUBLIC_NAMES)
# names recovered in this repo (names/index.tsv); same format
CRACKED_TSV = Path(paths.CRACKED)
CACHE_DIR = Path(paths.WORK) / 'datalib-names'
NAMEBOOK_VERSION = 10

ATOMS = ['POD', 'ARRAY', 'INLINE_ARRAY', 'BITFIELD']
STOR = ['INT8', 'INT16', 'INT32', 'INT64', 'UINT8', 'UINT16', 'UINT32', 'UINT64', 'FP32', 'FP64',
        'ENUM_INT8', 'ENUM_INT16', 'ENUM_INT32', 'ENUM_INT64', 'ENUM_UINT8', 'ENUM_UINT16', 'ENUM_UINT32',
        'ENUM_UINT64', 'STR', 'PTR', 'STRUCT']
SIZE = {'INT8': 1, 'INT16': 2, 'INT32': 4, 'INT64': 8, 'UINT8': 1, 'UINT16': 2, 'UINT32': 4, 'UINT64': 8,
        'FP32': 4, 'FP64': 8, 'ENUM_INT8': 1, 'ENUM_INT16': 2, 'ENUM_INT32': 4, 'ENUM_INT64': 8, 'ENUM_UINT8': 1,
        'ENUM_UINT16': 2, 'ENUM_UINT32': 4, 'ENUM_UINT64': 8, 'STR': 8, 'PTR': 8}
FMT = {'INT8': 'b', 'INT16': 'h', 'INT32': 'i', 'INT64': 'q', 'UINT8': 'B', 'UINT16': 'H', 'UINT32': 'I',
       'UINT64': 'Q', 'FP32': 'f', 'FP64': 'd', 'ENUM_INT8': 'b', 'ENUM_INT16': 'h', 'ENUM_INT32': 'i',
       'ENUM_INT64': 'q', 'ENUM_UINT8': 'B', 'ENUM_UINT16': 'H', 'ENUM_UINT32': 'I', 'ENUM_UINT64': 'Q'}
NONE32 = 0xFFFFFFFF


def dlsum(name: str) -> int:
    r = 5381
    for b in name.encode('utf-8'):
        r = (r * 33 + b) & 0xFFFFFFFF
    return (r - 5381) & 0xFFFFFFFF


# ---------------------------------------------------------------------------------------------------------------
# Typelib


class Member:
    __slots__ = ('index', 'name_off', 'name_len', 'name', 'atom', 'storage', 'bf', 'type_id', 'size', 'align',
                 'offset', 'default', 'flags')

    @property
    def array_len(self):
        return self.bf

    @property
    def bits(self):
        return self.bf & 0xFF

    @property
    def bit_offset(self):
        return self.bf >> 8


class Type:
    __slots__ = ('hash', 'name_off', 'name_len', 'name', 'flags', 'size', 'align', 'members')

    @property
    def is_union(self):
        return bool(self.flags & 4)


class Enum:
    __slots__ = ('hash', 'name_off', 'name_len', 'name', 'storage', 'values')  # values: [(value, name_len, name)]


class TypeLib:
    def __init__(self, data: bytes):
        _, self.version, T, E, M, V, A, D, S = struct.unpack_from('<4sI7I', data, 0)
        fixed = 36 + 4 * T + 4 * E + 36 * T + 32 * E + 16 * V + 8 * A + D + S
        msz = (len(data) - fixed) // M if M else 72
        if msz not in (52, 72) or fixed + msz * M != len(data):
            raise ValueError('unknown typelib layout')
        o = 36
        th = struct.unpack_from('<%dI' % T, data, o); o += 4 * T
        eh = struct.unpack_from('<%dI' % E, data, o); o += 4 * E
        td = [struct.unpack_from('<II2I2IIII', data, o + 36 * i) for i in range(T)]; o += 36 * T
        ed = [struct.unpack_from('<IIB3xIIIII', data, o + 32 * i) for i in range(E)]; o += 32 * E
        if msz == 72:
            md = [struct.unpack_from('<II4xBBHI2I2I2IIII', data, o + 72 * i) for i in range(M)]
        else:
            md = [struct.unpack_from('<IIBBHI2I2I2IIII', data, o + 52 * i) for i in range(M)]
        o += msz * M
        vd = [struct.unpack_from('<IIQ', data, o + 16 * i) for i in range(V)]; o += 16 * V
        ad = [struct.unpack_from('<II', data, o + 8 * i) for i in range(A)]; o += 8 * A
        defaults = data[o:o + D]; o += D
        strs = data[o:o + S]
        self.has_strings = S > 0

        offs = set()
        for t in td:
            offs.add(t[0]); offs.add(t[8])
        for m in md:
            offs.add(m[0]); offs.add(m[1])
        for e in ed:
            offs.add(e[0]); offs.add(e[7])
        for a in ad:
            offs.add(a[0])
        for v in vd:
            offs.add(v[1])
        offs.discard(NONE32)
        srt = sorted(offs)
        nxt = {a: b for a, b in zip(srt, srt[1:])}

        def length(off):
            if off == NONE32:
                return 0
            if strs:
                return strs.index(b'\0', off) - off
            return nxt[off] - off - 1 if off in nxt else -1

        def text(off):
            if not strs or off == NONE32 or off >= len(strs):
                return None
            return strs[off:strs.index(b'\0', off)].decode('utf-8', 'replace')

        self.types: dict[int, Type] = {}
        self.enums: dict[int, Enum] = {}
        for h, (no, fl, s32, s64, a32, a64, mc, ms, co) in zip(th, td):
            t = Type()
            t.hash, t.name_off, t.name_len, t.name = h, no, length(no), text(no)
            t.flags, t.size, t.align = fl, s64, a64
            t.members = []
            for i in range(ms, ms + mc):
                mno, mco, atom, stor, bf, tid, sz32, sz64, al32, al64, of32, of64, dvo, dvs, mfl = md[i]
                m = Member()
                m.index, m.name_off, m.name_len, m.name = i - ms, mno, length(mno), text(mno)
                m.atom = ATOMS[atom] if atom < 4 else str(atom)
                m.storage = STOR[stor] if stor < len(STOR) else str(stor)
                m.bf, m.type_id, m.size, m.align, m.offset, m.flags = bf, tid, sz64, al64, of64, mfl
                m.default = defaults[dvo:dvo + dvs] if dvo != NONE32 and dvs != NONE32 else None
                t.members.append(m)
            self.types[h] = t
        for h, (no, fl, stor, vc, vs, ac, as_, co) in zip(eh, ed):
            e = Enum()
            e.hash, e.name_off, e.name_len, e.name = h, no, length(no), text(no)
            e.storage = STOR[stor] if stor < len(STOR) else str(stor)
            e.values = []
            for i in range(vs, vs + vc):
                alias, cmt, val = vd[i]
                ano = ad[alias][0] if alias < len(ad) else NONE32
                e.values.append((val, length(ano), text(ano)))
            self.enums[h] = e
        self.sha1 = hashlib.sha1(data).hexdigest()

    @classmethod
    def load(cls, path):
        return cls(Path(path).read_bytes())


# ---------------------------------------------------------------------------------------------------------------
# Names


def filediver_dir():
    for p in FD_REPO_CANDIDATES:
        if (p / 'datalibrary').is_dir():
            return p
    return None


HD_KIND = {'float': ('POD', 'FP32'), 'uint': ('POD', 'UINT32'), 'int': ('POD', 'INT32'), 'byte': ('POD', 'UINT8'),
           'ulong': ('POD', 'UINT64'), 'ushort': ('POD', 'UINT16'), 'string': ('POD', 'STR'),
           'array': ('ARRAY', None)}


def kind_score(m: Member, hint, tl: TypeLib, names_by_hash):
    """+1 compatible, -1 incompatible, 0 unknown. hint: (atom, storage, type_name) from a source."""
    if hint is None:
        return 0
    atom, storage, tname = hint
    if atom == 'ARRAY':
        return 1 if m.atom in ('ARRAY', 'INLINE_ARRAY') else -1
    if m.atom in ('ARRAY', 'INLINE_ARRAY'):
        return -1
    if storage is not None:
        if m.storage == storage:
            return 1
        if storage in ('UINT8', 'INT8') and m.atom == 'BITFIELD':
            return 0
        if storage == 'UINT32' and m.storage in ('ENUM_UINT32', 'INT32'):
            return 0
        if storage == 'UINT8' and m.storage in ('ENUM_UINT8', 'INT8'):
            return 0
        return -1
    if tname is not None:
        if m.storage == 'STRUCT' or m.storage.startswith('ENUM'):
            return 1 if names_by_hash.get(m.type_id) == tname else 0
        return 0
    return 0


def default_score(m: Member, hd_default):
    if hd_default is None or m.default is None or m.atom != 'POD':
        return 0
    fmt = FMT.get(m.storage)
    if not fmt or len(m.default) != SIZE[m.storage]:
        return 0
    v = struct.unpack('<' + fmt, m.default)[0]
    try:
        d = float(hd_default)
    except (TypeError, ValueError):
        return 0
    if m.storage in ('FP32', 'FP64'):
        return 1 if (v == d or (abs(v - d) <= 1e-4 * max(1, abs(d)))) else -1
    return 1 if v == d else -1


def align(members, cands, score):
    """Order-preserving alignment of candidate names to members (both may have gaps), maximizing total score.
    score(i, j) -> None if member i cannot take candidate j, else a positive number."""
    n, m = len(members), len(cands)
    dp = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        row, below = dp[i], dp[i + 1]
        for j in range(m - 1, -1, -1):
            best = below[j] if below[j] > row[j + 1] else row[j + 1]
            s = score(i, j)
            if s is not None and s + below[j + 1] > best:
                best = s + below[j + 1]
            row[j] = best
    out = [None] * n
    i = j = 0
    while i < n and j < m:
        s = score(i, j)
        if s is not None and abs(dp[i][j] - (s + dp[i + 1][j + 1])) < 1e-9:
            out[i] = j; i += 1; j += 1
        elif abs(dp[i][j] - dp[i + 1][j]) < 1e-9:
            i += 1
        else:
            j += 1
    return out


def ambiguous(out, score):
    """Indexes whose match could slide: an unmatched member between the neighbouring matches could take the same
    candidate (or the member could take an unmatched candidate between them) with at least the same score. Equal
    name lengths next to an insertion make this common; such a name is a guess."""
    n = len(out)
    taken = {j for j in out if j is not None}
    matched = [i for i in range(n) if out[i] is not None]
    flags = set()
    for pos, i in enumerate(matched):
        j = out[i]
        s = score(i, j)
        lo_i = matched[pos - 1] if pos else -1
        hi_i = matched[pos + 1] if pos + 1 < len(matched) else n
        lo_j = out[lo_i] if pos else -1
        hi_j = out[hi_i] if pos + 1 < len(matched) else None
        for k in range(lo_i + 1, hi_i):
            if k != i and out[k] is None:
                t = score(k, j)
                if t is not None and t >= s:
                    flags.add(i); break
        if i in flags:
            continue
        top = hi_j if hi_j is not None else j + 64
        for jj in range(lo_j + 1, top):
            if jj != j and jj not in taken:
                try:
                    t = score(i, jj)
                except IndexError:
                    break
                if t is not None and t >= s:
                    flags.add(i); break
    return flags


def load_hd_types():
    out = {}
    d = HD_DIR / 'components'
    if not d.is_dir():
        return out
    for f in sorted(d.glob('*.json')):
        try:
            data = json.loads(f.read_text(encoding='utf-8'))
        except ValueError:
            continue
        for tname, members in data.items():
            out[tname] = [(mn, mv.get('type'), mv.get('subtype'), mv.get('default'), mv.get('description'))
                          for mn, mv in members.items()]
    return out


def load_hd_enums():
    out = {}
    d = HD_DIR / 'enums'
    if not d.is_dir():
        return out
    for f in sorted(d.glob('*.json')):
        try:
            data = json.loads(f.read_text(encoding='utf-8'))
        except ValueError:
            continue
        for ename, values in data.items():
            if isinstance(values, list):
                out[ename] = [v if isinstance(v, str) else v.get('name') for v in values]
            elif isinstance(values, dict):
                out[ename] = list(values.keys())
    return out


def load_old_typelibs():
    libs = []
    for p in sorted(OLD_TL_DIR.glob(OLD_TL_GLOB), reverse=True):  # newest first
        try:
            tl = TypeLib.load(p)
        except (ValueError, struct.error):
            continue
        if tl.has_strings:
            libs.append((p.parent.name, tl))
    return libs


GO_STRUCT = re.compile(r'^type\s+(\w+)\s+struct\s*\{(.*?)^\}', re.S | re.M)
GO_FIELD = re.compile(r'^\s*(\w+)(?:\s+([\w.\[\]*]+))?\s+`json:"([A-Za-z0-9_]+)', re.M)
GO_KIND = {'float32': ('POD', 'FP32'), 'float64': ('POD', 'FP64'), 'uint32': ('POD', 'UINT32'),
           'int32': ('POD', 'INT32'), 'uint16': ('POD', 'UINT16'), 'int16': ('POD', 'INT16'),
           'uint8': ('POD', 'UINT8'), 'int8': ('POD', 'INT8'), 'uint64': ('POD', 'UINT64'), 'int64': ('POD', 'INT64'),
           'stingray.Hash': ('POD', 'UINT64'), 'stingray.ThinHash': ('POD', 'UINT32'), 'string': ('POD', 'STR'),
           'DLHash': ('POD', 'UINT32')}


def go_hint(gotype):
    """(atom, storage, type name) for a Go field type, or None when it says nothing (bool: byte or bitfield)."""
    if gotype is None:
        return None
    if gotype.startswith('[]'):
        return ('ARRAY', None, None)
    if gotype.startswith('['):
        return None
    if gotype in GO_KIND:
        a, s = GO_KIND[gotype]
        return (a, s, None)
    if gotype in ('bool', 'any') or gotype.startswith('*'):
        return None
    name = gotype.split('.')[-1]
    if name.startswith('Simple'):
        name = name[len('Simple'):]
    return ('POD', None, name)


def load_filediver_structs():
    """Simple* structs carry snake_case json tags (and Go types) in declaration order; keyed by base name."""
    fd = filediver_dir()
    out = {}
    if not fd:
        return out
    for f in sorted((fd / 'datalibrary').glob('*.go')):
        src = f.read_text(encoding='utf-8', errors='replace')
        for name, body in GO_STRUCT.findall(src):
            fields = []
            for fname, gotype, tag in GO_FIELD.findall(body):
                if not gotype:  # embedded struct: the field name is its type
                    gotype = fname
                if tag.startswith('unk'):
                    continue
                fields.append((tag, go_hint(gotype)))
            if not fields:
                continue
            base = name[len('Simple'):] if name.startswith('Simple') else name
            out.setdefault(base, fields)
    return out


DL_NAMES_CRACKED = Path(paths.DL_NAMES_CRACKED)


def load_name_list():
    names = set()
    fd = filediver_dir()
    # filediver's public list and this repo's own recovered type names
    lists = [c / 'hashes/dl_type_names.txt' for c in FD_REPO_CANDIDATES] + [DL_NAMES_CRACKED]
    for path in dict.fromkeys(lists):
        if path.exists():
            for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
                line = line.strip()
                if line and not line.startswith('//'):
                    names.add(line)
    return names


ORDINAL_WORDS = [['first', 'second', 'third', 'fourth', 'fifth', 'sixth'],
                 ['primary', 'secondary', 'tertiary', 'quaternary', 'quinary'],
                 ['primary', 'secondary', 'tertiary', 'quarternary'],
                 ['min', 'max'], ['start', 'end'], ['inner', 'outer'], ['near', 'far'], ['enter', 'exit'],
                 ['begin', 'end'], ['left', 'right'], ['x', 'y', 'z', 'w'], ['a', 'b', 'c', 'd']]


def ordinal_steps(name, step):
    """Names one step along an ordinal or number token of `name` (step +1 or -1)."""
    toks = name.split('_')
    out = []
    for k, tok in enumerate(toks):
        if tok.isdigit():
            n = int(tok) + step
            if n >= 0:
                out.append('_'.join(toks[:k] + [str(n)] + toks[k + 1:]))
        for seq in ORDINAL_WORDS:
            if tok in seq:
                j = seq.index(tok) + step
                if 0 <= j < len(seq):
                    out.append('_'.join(toks[:k] + [seq[j]] + toks[k + 1:]))
    return out


def snake(type_name):
    special = {'CApiVector2': 'vec2', 'CApiVector3': 'vec3', 'CApiVector4': 'vec4', 'CApiMatrix4x4': 'matrix'}
    if type_name in special:
        return special[type_name]
    return re.sub(r'(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])', '_', type_name).lower()


class NameBook:
    """Names for one typelib. JSON-serializable; cached per typelib SHA-1 in work/hd2/datalib-names/."""

    def __init__(self, tl: TypeLib):
        self.types: dict[int, str] = {}
        self.members: dict[int, list] = {}   # type hash -> [[name, source, description] or None per member]
        self.enums: dict[int, str] = {}
        self.enum_values: dict[int, dict] = {}  # enum hash -> {value: name}
        self.build(tl)

    def build(self, tl: TypeLib):
        old = load_old_typelibs()
        hd = load_hd_types()
        hd_enums = load_hd_enums()
        fd = load_filediver_structs()
        pool = load_name_list() | set(hd) | set(hd_enums)
        for _, otl in old:
            pool.update(t.name for t in otl.types.values() if t.name)
            pool.update(e.name for e in otl.enums.values() if e.name)
        for members in hd.values():
            pool.update(x[2] for x in members if x[2])
            pool.update(x[1] for x in members if x[1] and x[1] not in HD_KIND)
        by_hash = {dlsum(n): n for n in pool}

        for h, t in tl.types.items():
            n = t.name or by_hash.get(h)
            if n and (t.name or t.name_len in (-1, len(n))):
                self.types[h] = n
        for h, e in tl.enums.items():
            n = e.name or by_hash.get(h)
            if n and (e.name or e.name_len in (-1, len(n))):
                self.enums[h] = n
        names_by_hash = dict(self.types)
        names_by_hash.update(self.enums)

        for h, t in tl.types.items():
            if tl.has_strings:
                self.members[h] = [[m.name, 'typelib', None] for m in t.members]
                continue
            out = [None] * len(t.members)
            tname = self.types.get(h)
            # 1. old named typelibs (exact kinds known), newest first
            for label, otl in old:
                ot = otl.types.get(h)
                if not ot:
                    continue
                cands = ot.members

                def sc(i, j, t=t, cands=cands):
                    m, c = t.members[i], cands[j]
                    if m.name_len != len(c.name):
                        return None
                    k = 1 if (m.atom == c.atom and m.storage == c.storage) else -0.5
                    if m.offset == c.offset:
                        k += 0.25
                    return 2 + k
                res = align(t.members, cands, sc)
                amb = ambiguous(res, sc)
                for i, j in enumerate(res):
                    if j is not None and out[i] is None:
                        out[i] = [cands[j].name + ('?' if i in amb else ''), 'tl:' + label, None]
                # Moved fields: order-preserving alignment cannot follow a member that changed position. Name a
                # leftover member when exactly one unused old name has its length and kind, and no other leftover
                # member shares that length and kind.
                used = {s[0].rstrip('?') for s in out if s}
                spare = {}
                for c in cands:
                    if c.name not in used:
                        spare.setdefault((len(c.name), c.atom, c.storage, c.type_id), []).append(c.name)
                left = {}
                for i, m in enumerate(t.members):
                    if out[i] is None:
                        left.setdefault((m.name_len, m.atom, m.storage, m.type_id), []).append(i)
                for k, idx in left.items():
                    if len(idx) == 1 and len(spare.get(k, [])) == 1:
                        out[idx[0]] = [spare[k][0], 'tl:' + label + ':moved', None]
            # 2. HelldiversData (newer names, defaults, descriptions)
            if tname and tname in hd:
                cands = hd[tname]

                def sc(i, j, t=t, cands=cands):
                    m = t.members[i]
                    nm, ty, sub, dflt, desc = cands[j]
                    if m.name_len != len(nm):
                        return None
                    hint = HD_KIND.get(ty)
                    hint = (hint[0], hint[1], None) if hint else ('POD', None, ty)
                    k = kind_score(m, hint, tl, names_by_hash)
                    d = default_score(m, dflt)
                    if k < 0 or d < 0:
                        return None
                    return 2 + k + d
                res = align(t.members, cands, sc)
                amb = ambiguous(res, sc)
                for i, j in enumerate(res):
                    if j is None:
                        continue
                    nm, desc = cands[j][0] + ('?' if i in amb else ''), cands[j][4]
                    if out[i] is None:
                        out[i] = [nm, 'hd', desc]
                    elif out[i][0] == nm and desc:
                        out[i][2] = desc
            # 3. filediver Simple* structs (json tags)
            if tname:
                tags = fd.get(tname) or fd.get(tname.removesuffix('Data')) or fd.get(tname.removesuffix('Component'))
                if tags:
                    def sc(i, j, t=t, tags=tags):
                        m = t.members[i]
                        if m.name_len != len(tags[j][0]):
                            return None
                        hint = tags[j][1]
                        if hint is None:  # bool / fixed array: a byte, bitfield or inline array
                            ok = m.storage in ('UINT8', 'INT8') or m.atom in ('BITFIELD', 'INLINE_ARRAY')
                            return 2 if ok else None
                        k = kind_score(m, hint, tl, names_by_hash)
                        return None if k <= 0 else 2 + k
                    res = align(t.members, tags, sc)
                    amb = ambiguous(res, sc)
                    for i, j in enumerate(res):
                        if j is not None and out[i] is None:
                            out[i] = [tags[j][0] + ('?' if i in amb else ''), 'fd', None]
            self.members[h] = out
        if not tl.has_strings:
            self.label_members(tl)

        for h, e in tl.enums.items():
            ename = self.enums.get(h)
            vals = {}
            if tl.has_strings:
                vals = {v: n for v, _, n in e.values if n}
            else:
                # Values get inserted mid-enum between builds, so align by order (value order), not by value:
                # names must match in length, the same value scores a bonus, and no name is used twice.
                cur = sorted(e.values)
                for label, otl in old:
                    oe = otl.enums.get(h)
                    if not oe:
                        continue
                    cands = sorted((v, n) for v, _, n in oe.values if n)

                    def sc(i, j, cur=cur, cands=cands):
                        if cur[i][1] != len(cands[j][1]):
                            return None
                        return 2.5 if cur[i][0] == cands[j][0] else 2
                    used = set(vals.values())
                    res = align(cur, cands, sc)
                    amb = ambiguous(res, sc)
                    for i, j in enumerate(res):
                        if j is not None and i not in amb and cur[i][0] not in vals and cands[j][1] not in used:
                            vals[cur[i][0]] = cands[j][1]
                            used.add(cands[j][1])
                if ename and ename in hd_enums:
                    cands = [c for c in hd_enums[ename] if c]
                    used = set(vals.values())

                    def sc(i, j, cur=cur, cands=cands):
                        if cur[i][1] != len(cands[j]):
                            return None
                        return 2.5 if vals.get(cur[i][0]) == cands[j] else 2
                    res = align(cur, cands, sc)
                    amb = ambiguous(res, sc)
                    for i, j in enumerate(res):
                        if j is not None and i not in amb and cur[i][0] not in vals and cands[j] not in used:
                            vals[cur[i][0]] = cands[j]
                            used.add(cands[j])
            self.enum_values[h] = vals

    def label_members(self, tl: TypeLib):
        """Names for members no source names, in order of preference:
          ordinal  the next / previous ordinal or number of a named neighbour with exactly the right length
                   (tertiary_fire_mode -> quarternary_fire_mode, foo_1 -> foo_2): a guess at the real name, '?'
          type     ~<snake_case of the member's struct or enum type> (+ 's' for arrays): a label, '~'
          anchor   ~after_<previous named member> (or ~before_<next>): a label that says where the field is
        """
        for h, t in tl.types.items():
            out = self.members.get(h)
            if not out:
                continue
            real = [(s[0].rstrip('?') if s and s[1] != 'label' else None) for s in out]
            for i, m in enumerate(t.members):
                if out[i]:
                    continue
                prev = next((real[k] for k in range(i - 1, -1, -1) if real[k]), None)
                nxt = next((real[k] for k in range(i + 1, len(out)) if real[k]), None)
                g = None
                for base, step in ((prev, 1), (nxt, -1)):
                    if base and not g:
                        for c in ordinal_steps(base, step):
                            if len(c) == m.name_len and c not in real:
                                g = [c + '?', 'ordinal', None]
                                break
                if not g and m.type_id and (m.storage == 'STRUCT' or m.storage.startswith('ENUM')):
                    tn = self.types.get(m.type_id) or self.enums.get(m.type_id)
                    if tn:
                        g = ['~' + snake(tn) + ('s' if m.atom in ('ARRAY', 'INLINE_ARRAY') else ''), 'label', None]
                if not g:
                    g = ['~after_' + prev if prev else '~before_' + nxt if nxt else '~field', 'label', None]
                out[i] = g

    def to_json(self):
        return {'version': NAMEBOOK_VERSION,
                'types': {'%08x' % k: v for k, v in self.types.items()},
                'enums': {'%08x' % k: v for k, v in self.enums.items()},
                'members': {'%08x' % k: v for k, v in self.members.items()},
                'enum_values': {'%08x' % k: {str(a): b for a, b in v.items()} for k, v in self.enum_values.items()}}

    @classmethod
    def from_json(cls, d):
        self = cls.__new__(cls)
        self.types = {int(k, 16): v for k, v in d['types'].items()}
        self.enums = {int(k, 16): v for k, v in d['enums'].items()}
        self.members = {int(k, 16): v for k, v in d['members'].items()}
        self.enum_values = {int(k, 16): {int(a): b for a, b in v.items()} for k, v in d['enum_values'].items()}
        return self

    @classmethod
    def for_typelib(cls, tl: TypeLib, rebuild=False):
        path = CACHE_DIR / ('%s.json' % tl.sha1)
        sources = source_fingerprint()
        if path.exists() and not rebuild:
            d = json.loads(path.read_text(encoding='utf-8'))
            if d.get('version') == NAMEBOOK_VERSION and d.get('sources') == sources:
                return cls.from_json(d)
        book = cls(tl)
        path.parent.mkdir(parents=True, exist_ok=True)
        d = book.to_json()
        d['sources'] = sources
        path.write_text(json.dumps(d), encoding='utf-8')
        return book


def source_fingerprint():
    """Which name sources exist (old typelibs, HelldiversData, filediver): a new one invalidates cached names."""
    parts = ['%s:%d' % (p.parent.name, p.stat().st_size) for p in sorted(OLD_TL_DIR.glob(OLD_TL_GLOB))]
    hd = HD_DIR / 'components'
    parts.append('hd:%d' % (len(list(hd.glob('*.json'))) if hd.is_dir() else 0))
    fd = filediver_dir()
    parts.append('fd:%d' % (len(list((fd / 'datalibrary').glob('*.go'))) if fd else 0))
    parts.append('dlc:%d' % (DL_NAMES_CRACKED.stat().st_size if DL_NAMES_CRACKED.exists() else 0))
    parts += ['dln:%d' % (c / 'hashes/dl_type_names.txt').stat().st_size for c in FD_REPO_CANDIDATES
              if (c / 'hashes/dl_type_names.txt').exists()]
    return hashlib.sha1('|'.join(parts).encode()).hexdigest()[:12]


# ---------------------------------------------------------------------------------------------------------------
# Hash names (resource names, thin hashes)


class HashNames:
    def __init__(self):
        self.m64, self.t32 = {}, {}
        for path in (HASH_TSV, CRACKED_TSV):
            if path.exists():
                self._read(path)

    _shared = None

    @classmethod
    def shared(cls):
        if cls._shared is None:
            cls._shared = cls()
        return cls._shared

    def _read(self, path):
        with open(path, encoding='utf-8') as f:
            for line in f:
                if line.startswith('#'):
                    continue
                p = line.rstrip('\n').split('\t')
                if len(p) < 3:
                    continue
                if p[0] == 'murmur64':
                    self.m64.setdefault(int(p[1], 16), p[2])
                elif p[0] == 'thin32':
                    self.t32.setdefault(int(p[1], 16), p[2])


# ---------------------------------------------------------------------------------------------------------------
# Decoding


def f32(raw: bytes):
    v = struct.unpack('<f', raw)[0]
    if math.isnan(v) or math.isinf(v):
        return str(v)
    for d in range(6, 10):
        s = float('%.*g' % (d, v))
        if struct.pack('<f', s) == raw:
            return s
    return v


class Decoder:
    def __init__(self, tl: TypeLib, book: NameBook, hashes: HashNames | None = None, enum_map=None):
        """enum_map: {enum hash: {value: value in the other build}} to write enum values in another build's
        numbering (see enum_translation); a value with no counterpart is written '#old<N>'."""
        self.tl, self.book, self.h = tl, book, hashes or HashNames()
        self.enum_map = enum_map or {}
        self.cidx = dlsum('ComponentIndexData')
        self._names = {}

    def member_names(self, t: Type):
        got = self._names.get(t.hash)
        if got:
            return got
        src = self.book.members.get(t.hash) or [None] * len(t.members)
        names, seen = [], set()
        for m, s in zip(t.members, src):
            n = s[0] if s else 'unk_%x_l%d' % (m.offset, m.name_len)
            if n in seen:
                n = '%s@%x' % (n, m.offset)
            seen.add(n)
            names.append(n)
        self._names[t.hash] = names
        return names

    def type_name(self, h):
        return self.book.types.get(h) or self.book.enums.get(h) or '%08x' % h

    def scalar(self, data, at, storage, type_id, member_name=''):
        if storage == 'STR':
            off = struct.unpack_from('<q', data, at)[0]
            if off < 0:
                return None
            p = self.base + off
            end = data.index(b'\0', p)
            return data[p:end].decode('utf-8', 'replace')
        if storage == 'FP32':
            return f32(data[at:at + 4])
        v = struct.unpack_from('<' + FMT[storage], data, at)[0]
        if storage.startswith('ENUM'):
            return self.enum_name(type_id, v)
        if storage == 'UINT64' and v:
            n = self.h.m64.get(v)
            if n:
                return n
            return '0x%016x' % v if v > 0xFFFFFFFF else v
        if storage == 'UINT32' and v > 0xFFFF:
            n = self.h.t32.get(v)
            if n:
                return '~' + n
        return v

    def enum_name(self, type_id, v):
        n = self.book.enum_values.get(type_id, {}).get(v)
        tr = self.enum_map.get(type_id)
        if n is None:
            # unnamed: the number only means something within one build ('#N'), or in the other build's numbering
            if tr is not None:
                return '#%d' % tr[v] if v in tr else '#old%d' % v
            return '#%d' % v
        en = self.book.enums.get(type_id)
        if en and n.startswith(en + '_'):
            n = n[len(en) + 1:]
        return n

    def struct(self, data, at, t: Type, depth=0):
        if depth > 64:
            return '<depth>'
        names = self.member_names(t)
        if t.is_union:
            # Only one member is live. The selector (u32) follows the largest member: union type hash + 1 + index.
            end = max(m.offset + m.size for m in t.members)
            sel = struct.unpack_from('<I', data, at + ((end + 3) & ~3))[0]
            idx = (sel - t.hash - 1) & 0xFFFFFFFF
            if idx >= len(t.members):
                return {'@union_selector': '0x%08x' % sel}
            m = t.members[idx]
            return {names[idx]: self.member(data, at + m.offset, m, depth)}
        out = {}
        for m, n in zip(t.members, names):
            out[n] = self.member(data, at + m.offset, m, depth)
        return out

    def element(self, data, at, storage, type_id, depth):
        if storage == 'STRUCT':
            t = self.tl.types.get(type_id)
            return self.struct(data, at, t, depth + 1) if t else data[at:at + 8].hex()
        if storage == 'PTR':
            off = struct.unpack_from('<q', data, at)[0]
            if off < 0:
                return None
            t = self.tl.types.get(type_id)
            key = (self.base + off, type_id)
            if t is None or key in self.visiting:
                return {'@ptr': off}
            self.visiting.add(key)
            try:
                return self.struct(data, self.base + off, t, depth + 1)
            finally:
                self.visiting.discard(key)
        return self.scalar(data, at, storage, type_id)

    def esize(self, storage, type_id):
        if storage == 'STRUCT':
            t = self.tl.types.get(type_id)
            return t.size if t else 8
        return SIZE[storage]

    def member(self, data, at, m: Member, depth):
        if m.atom == 'POD':
            return self.element(data, at, m.storage, m.type_id, depth)
        if m.atom == 'BITFIELD':
            word = int.from_bytes(data[at:at + SIZE.get(m.storage, 4)], 'little')
            v = (word >> m.bit_offset) & ((1 << m.bits) - 1) if m.bits else word
            return self.enum_name(m.type_id, v) if m.storage.startswith('ENUM') else v
        if m.atom == 'INLINE_ARRAY':
            n = m.array_len
            es = m.size // n if n else 0
            vals = [self.element(data, at + i * es, m.storage, m.type_id, depth) for i in range(n)]
            if m.storage == 'UINT8' and n > 16:
                return bytes(v for v in vals).hex()
            return vals
        if m.atom == 'ARRAY':
            off, cnt = struct.unpack_from('<qI', data, at)
            if off < 0 or cnt == 0:
                return []
            es = self.esize(m.storage, m.type_id)
            p = self.base + off
            return [self.element(data, p + i * es, m.storage, m.type_id, depth) for i in range(cnt)]
        return data[at:at + m.size].hex()

    def instance(self, data, pos):
        magic, ver, th, size, is64 = struct.unpack_from('<4sIIIB', data, pos)
        self.base = pos + 24
        self.visiting = set()
        t = self.tl.types.get(th)
        if t is None:
            return th, size, None
        val = self.struct(data, self.base, t)
        val = self.key_components(t, val)
        return th, size, val

    def key_components(self, t: Type, val):
        """<X>ComponentData = {ComponentIndexData index[N]; <X>Component data[M]} -> {entity name: record}."""
        if len(t.members) != 2 or t.members[0].type_id != self.cidx:
            return val
        names = self.member_names(t)
        index, records = val[names[0]], val[names[1]]
        if not isinstance(index, list) or not isinstance(records, list):
            return val
        keyed = {}
        for e in index:
            vals = list(e.values())
            ent, rec = vals[0], vals[1]
            if not ent or not isinstance(rec, int) or rec >= len(records):
                continue
            key = ent if isinstance(ent, str) else ('0x%016x' % ent if isinstance(ent, int) else str(ent))
            if key in keyed:
                key = '%s#%d' % (key, rec)
            keyed[key] = records[rec]
        return {'@entities': dict(sorted(keyed.items()))}

    def file(self, path):
        data = Path(path).read_bytes()
        out, pos, i = [], 0, 0
        while True:
            q = data.find(b'LDLD', pos)
            if q < 0:
                break
            prefix = data[pos:q]
            th, size, val = self.instance(data, q)
            rec = {'type': self.type_name(th)}
            if prefix and i > 0 or (i == 0 and len(prefix) > 4):
                rec['prefix'] = prefix.hex()
            rec['value'] = val
            out.append(rec)
            pos = q + 24 + size
            i += 1
        return out


def datalib_files(d: Path, only=None):
    for p in sorted(d.glob('*.dl_bin')):
        if only and not any(o in p.stem for o in only):
            continue
        yield p


# ---------------------------------------------------------------------------------------------------------------
# Enum value guesses from data links (names newer than the last named typelib)


class _Tag(tuple):
    """(enum hash, value) left in place of an enum value by _TagDecoder."""


class _TagDecoder(Decoder):
    def enum_name(self, type_id, v):
        return _Tag((type_id, v))


def _enum_prefixes(book):
    out = {}
    for h, vals in book.enum_values.items():
        ns = [n.rstrip('?') for n in vals.values()]
        if ns:
            p = os.path.commonprefix(ns)
            out[h] = p[:p.rfind('_') + 1] if '_' in p else ''
    return out


def _observations(datalib: Path, tl: TypeLib, book: NameBook):
    """Entity links: (component, field path, enum) -> {(entity path, value)}. Sibling links: (enum a, field a,
    enum b, field b) -> {(value a, value b)} for enum fields side by side in one struct."""
    dec = _TagDecoder(tl, book)
    ent, sib = collections.defaultdict(set), collections.defaultdict(set)

    def comp_walk(x, path, entity, comp):
        if isinstance(x, _Tag):
            ent[(comp, path, x[0])].add((entity, x[1]))
        elif isinstance(x, dict):
            for k, v in x.items():
                comp_walk(v, path + '.' + k, entity, comp)
        elif isinstance(x, list):
            for v in x[:8]:
                comp_walk(v, path + '[]', entity, comp)

    def sib_walk(x):
        if isinstance(x, dict):
            tags = [(k, v) for k, v in x.items() if isinstance(v, _Tag)]
            for fa, (ea, va) in tags:
                for fb, (eb, vb) in tags:
                    if ea != eb:
                        sib[(ea, fa, eb, fb)].add((va, vb))
            for v in x.values():
                sib_walk(v)
        elif isinstance(x, list):
            for v in x:
                sib_walk(v)

    for p in datalib_files(datalib):
        try:
            recs = dec.file(p)
        except (struct.error, IndexError, ValueError):
            continue  # a file this build's decoder cannot read (zone data before 5.0.0) gives no observations
        for r in recs:
            v = r['value']
            if isinstance(v, dict) and '@entities' in v:
                for entity, rec in v['@entities'].items():
                    if not entity.startswith('0x'):
                        comp_walk(rec, '', entity, r['type'])
            sib_walk(v)
    return ent, sib


def guess_enum_values(datalib: Path, tl: TypeLib, book: NameBook, hide=None, rounds=4, obs=None):
    """Guess unnamed enum values from data links, repeating until nothing new is found:
      entity rule:  name = prefix + glue1 + <entity file or folder name> + glue2 (e.g. AbilityId_complex_reload_<weapon>)
      sibling rule: name = prefix + glue + <suffix of a sibling enum value> (e.g. ProjectileType_X ->
                    DamageInfoType_Projectile_X)
    A rule is kept only when, on pairs whose names are known, at least 95% (and >= 5) of its exact-length candidates
    are right. A guess must have the value's exact name length, agree across every link, and be unused.
    hide: {enum: set(values)} treated as unnamed (held-out test). Returns ({enum: {value: name}}, rules)."""
    ent, sib = obs or _observations(datalib, tl, book)
    names = {h: {v: n.rstrip('?') for v, n in vals.items() if not (hide and v in hide.get(h, ()))}
             for h, vals in book.enum_values.items()}
    lens = {h: {v: l for v, l, _ in e.values} for h, e in tl.enums.items()}
    pref = _enum_prefixes(book)
    guesses, rules = {}, []

    def entity_part(path, isbase):
        parts = path.split('/')
        return parts[-1] if isbase or len(parts) < 2 else parts[-2]

    def accept(right, wrong):
        return right >= 5 and right >= 0.95 * (right + wrong)

    for _ in range(rounds):
        cands = collections.defaultdict(lambda: collections.defaultdict(set))
        rules = []
        for (comp, path, e), ps in ent.items():
            if e not in pref:
                continue
            glue = collections.Counter()
            for entity, v in ps:
                n = names.get(e, {}).get(v)
                if not n:
                    continue
                suf = n[len(pref[e]):]
                for isbase in (True, False):
                    b = entity_part(entity, isbase)
                    i = suf.lower().find(b.lower())
                    if i >= 0:
                        glue[(suf[:i], suf[i + len(b):], isbase)] += 1
            for (g1, g2, isbase), cnt in glue.most_common(3):
                if cnt < 5:
                    break
                right = wrong = 0
                for entity, v in ps:
                    n = names.get(e, {}).get(v)
                    cand = pref[e] + g1 + entity_part(entity, isbase) + g2
                    if n and len(cand) == len(n):
                        right += cand.lower() == n.lower()
                        wrong += cand.lower() != n.lower()
                if accept(right, wrong):
                    rules.append(('entity', comp, path, e, g1, g2, isbase, right, right + wrong))
                    for entity, v in ps:
                        if v not in names.get(e, {}):
                            c = pref[e] + g1 + entity_part(entity, isbase) + g2
                            cands[e][v].add(c if len(c) == lens[e].get(v) else '!' + c)
                    break
        for (ea, fa, eb, fb), ps in sib.items():
            if ea not in pref or eb not in pref:
                continue
            glue = collections.Counter()
            for va, vb in ps:
                na, nb = names.get(ea, {}).get(va), names.get(eb, {}).get(vb)
                if na and nb:
                    sa, sb = na[len(pref[ea]):], nb[len(pref[eb]):]
                    if sa and sb.lower().endswith(sa.lower()):
                        glue[sb[:len(sb) - len(sa)]] += 1
            for g, cnt in glue.most_common(3):
                if cnt < 5:
                    break
                right = wrong = 0
                for va, vb in ps:
                    na, nb = names.get(ea, {}).get(va), names.get(eb, {}).get(vb)
                    if na and nb:
                        cand = pref[eb] + g + na[len(pref[ea]):]
                        if len(cand) == len(nb):
                            right += cand == nb
                            wrong += cand != nb
                if accept(right, wrong):
                    rules.append(('sibling', ea, fa, eb, fb, g, right, right + wrong))
                    for va, vb in ps:
                        na = names.get(ea, {}).get(va)
                        if na and vb not in names.get(eb, {}):
                            c = pref[eb] + g + na[len(pref[ea]):]
                            cands[eb][vb].add(c if len(c) == lens[eb].get(vb) else '!' + c)
                    break
        new = 0
        for e, m in cands.items():
            used = {n.lower() for n in names.get(e, {}).values()}
            for v, cs in m.items():
                good = {c for c in cs if not c.startswith('!')}
                if len(good) == 1:
                    c = good.pop()
                    if c.lower() not in used:
                        names.setdefault(e, {})[v] = c
                        guesses.setdefault(e, {})[v] = c
                        used.add(c.lower())
                        new += 1
        if not new:
            break
    return guesses, rules


def find_jump_switch(img: bytes, count: int):
    """An MSVC jump-table switch over values 1..count in a mapped game.dll image: `dec r; cmp r, count-1; ja
    default; ...; mov r, [rB + r*4 + table]` with rB = image base. Returns (table rva, default rva) of the switch
    with the most distinct cases, or None."""
    import capstone
    pe = struct.unpack_from('<I', img, 0x3C)[0]
    nsec, opt = struct.unpack_from('<H', img, pe + 6)[0], struct.unpack_from('<H', img, pe + 20)[0]
    text = None
    for i in range(nsec):
        o = pe + 24 + opt + 40 * i
        if img[o:o + 5] == b'.text':
            vs, va = struct.unpack_from('<II', img, o + 8)
            text = (va, va + vs)
    if not text:
        return None
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    md.detail = True
    best = None
    for m in re.finditer(re.escape(struct.pack('<I', count - 1)), img[:text[1]]):
        at = m.start()
        if at < text[0]:
            continue
        for back in (1, 2, 3):
            ins = list(md.disasm(img[at - back:at + 48], at - back))
            if len(ins) >= 4 and ins[0].mnemonic == 'cmp' and ins[1].mnemonic == 'ja':
                break
        else:
            continue
        default = ins[1].operands[0].imm
        table = None
        for i in ins[2:7]:
            if i.mnemonic == 'mov' and len(i.operands) == 2 and i.operands[1].type == capstone.x86.X86_OP_MEM \
                    and i.operands[1].mem.scale == 4 and i.operands[1].mem.disp > 0:
                table = i.operands[1].mem.disp
                break
        if not table or table + 4 * count > len(img):
            continue
        tg = [struct.unpack_from('<i', img, table + 4 * k)[0] for k in range(count)]
        if not all(text[0] <= t < text[1] for t in tg):
            continue
        n = len(set(tg))
        if not best or n > best[2]:
            best = (table, default, n)
    return best[:2] if best else None


STOP_TOKENS = {'StingrayEntityRoot', 'open', 'close', 'dead', 'melee', 'idle', 'root', 'default', 'enabled'}


def code_evidence(img: bytes, table: int, default: int, count: int, t32: dict):
    """For each enum value with a case of its own: resolved thin-hash constants and identifier-like strings in the
    case code and its first three callees. Only distinctive names (found for at most 3 values, not generic) are
    kept."""
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    md.detail = True
    md.skipdata = True

    def scan(start, limit, stop_jmp):
        consts, calls, strs = [], [], []
        for i in md.disasm(img[start:start + limit * 8], start):
            if i.id == 0:
                continue
            if i.mnemonic == 'int3':
                break
            for op in i.operands:
                if op.type == capstone.x86.X86_OP_IMM:
                    if i.mnemonic == 'call':
                        calls.append(op.imm)
                    elif 0xFFFF < (op.imm & 0xFFFFFFFF) < 0xFFFF0000:
                        consts.append(op.imm & 0xFFFFFFFF)
                elif op.type == capstone.x86.X86_OP_MEM and op.mem.base == capstone.x86.X86_REG_RIP:
                    a = i.address + i.size + op.mem.disp
                    if 0 < a < len(img):
                        e = img.find(b'\0', a, a + 100)
                        t = img[a:e]
                        if 5 <= len(t) and re.fullmatch(rb'[a-z][a-z0-9_]+', t):
                            strs.append(t.decode())
            limit -= 1
            if i.mnemonic == 'ret' or (stop_jmp and i.mnemonic == 'jmp') or limit <= 0:
                break
        return consts, calls, strs

    tg = {}
    for v in range(1, count + 1):
        t = struct.unpack_from('<i', img, table + 4 * (v - 1))[0]
        if t != default:
            tg[v] = t
    shared = collections.Counter(tg.values())
    ev, seen = {}, collections.Counter()
    for v, t in tg.items():
        if shared[t] > 1:
            continue
        consts, calls, strs = scan(t, 60, True)
        for c in calls[:3]:
            if 0 < c < len(img):
                cc, _, ss = scan(c, 400, False)
                consts += cc
                strs += ss
        names = sorted(({t32[c] for c in consts if c in t32} | set(strs)) - STOP_TOKENS)
        if names:
            ev[v] = names
            seen.update(names)
    return {v: [n for n in ns if seen[n] <= 3] for v, ns in ev.items() if any(seen[n] <= 3 for n in ns)}


RECORD_KEYS = {'type', 'id', 'key', 'name'}


def enum_labels(book: NameBook, tl: TypeLib, obs, datalib: Path):
    """'~' labels for enum values with no name and no guess, from who uses them:
      entity users   ~<field>:<entity file name>[+N]        (e.g. ~ability:sledge_hammer)
      sibling users  ~<field>_of:<sibling value>[+N]        (e.g. ~damage_info_type_of:Rocket_70mm)
      code           ~code:<distinctive names in its case>  (AbilityId's game.dll switch; needs the game.dll
                                                             image named by "decrypted_dll" in config.local.json)"""
    ent, sib = obs
    pref = _enum_prefixes(book)
    users = collections.defaultdict(lambda: collections.defaultdict(list))
    for (comp, path, e), ps in ent.items():
        leaf = path.rsplit('.', 1)[-1].replace('[]', '').lstrip('~')
        for entity, v in ps:
            if v not in book.enum_values.get(e, {}):
                users[e][v].append((0, leaf, entity.split('/')[-1]))
    for (ea, fa, eb, fb), ps in sib.items():
        # only a record's key names its other fields (ProjectileInfo.type -> its damage_info_type)
        if fa not in RECORD_KEYS or fb in RECORD_KEYS:
            continue
        for va, vb in ps:
            na = book.enum_values.get(ea, {}).get(va)
            if not na or na.endswith('_None') or vb in book.enum_values.get(eb, {}):
                continue
            if na.startswith('~'):  # a labelled key passes on what it was labelled after (second pass)
                src = re.split(r'[+#]', na.split(':', 1)[-1])[0]
            else:
                src = na.rstrip('?')[len(pref.get(ea, '')):]
            users[eb][vb].append((1, fb, src))
    out = {}
    for e, m in users.items():
        for v, us in m.items():
            kind = min(u[0] for u in us)
            us = [u for u in us if u[0] == kind]
            leaf = collections.Counter(u[1] for u in us).most_common(1)[0][0].lstrip('~')
            who = sorted({u[2] for u in us if u[1].lstrip('~') == leaf})
            more = '+%d' % (len(who) - 1) if len(who) > 1 else ''
            out.setdefault(e, {})[v] = ('~%s:%s%s' if kind == 0 else '~%s_of:%s%s') % (leaf, who[0], more)
    img_path = Path(paths.DECRYPTED_DLL or 'none')   # optional game.dll image (config.local.json)
    ab = dlsum('AbilityId')
    if img_path.exists() and ab in tl.enums:
        img = img_path.read_bytes()
        count = max(v for v, _, _ in tl.enums[ab].values)  # cases 1..max
        sw = find_jump_switch(img, count)
        if sw:
            for v, ns in code_evidence(img, sw[0], sw[1], count, HashNames().t32).items():
                if v not in book.enum_values.get(ab, {}) and v not in out.get(ab, {}):
                    out.setdefault(ab, {})[v] = '~code:' + '+'.join(ns[:2])
    for e, m in out.items():  # labels must be unique within an enum
        c = collections.Counter(m.values())
        for v in m:
            if c[m[v]] > 1:
                m[v] = '%s#%d' % (m[v], v)
    return out


def with_guesses(book: NameBook, tl: TypeLib, datalib: Path):
    """The name book plus, from this datalib's data links, enum value guesses (marked '?') and labels for the rest
    ('~', see enum_labels). Cached per typelib and generated_entities content."""
    ents = datalib / 'generated_entities.dl_bin'
    if not ents.exists():
        return book
    key = hashlib.sha1(ents.read_bytes()).hexdigest()[:12]
    path = CACHE_DIR / ('%s.guesses5.%s.%s.json' % (tl.sha1, key, book_tag(book)))
    if path.exists():
        d = json.loads(path.read_text(encoding='utf-8'))
    else:
        obs = _observations(datalib, tl, book)
        g, _ = guess_enum_values(datalib, tl, book, obs=obs)
        gb = NameBook.from_json(book.to_json())
        for h, m in g.items():
            for v, n in m.items():
                gb.enum_values.setdefault(h, {}).setdefault(v, n + '?')
        labels = enum_labels(gb, tl, obs, datalib)
        for h, m in labels.items():  # second pass: labelled keys label the values their records point at
            for v, n in m.items():
                gb.enum_values.setdefault(h, {}).setdefault(v, n)
        for h, m in enum_labels(gb, tl, obs, datalib).items():
            for v, n in m.items():
                labels.setdefault(h, {}).setdefault(v, n)
        d = {'guesses': {'%08x' % h: {str(v): n for v, n in m.items()} for h, m in g.items()},
             'labels': {'%08x' % h: {str(v): n for v, n in m.items()} for h, m in labels.items()}}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(d), encoding='utf-8')
    out = NameBook.from_json(book.to_json())
    for h, m in d['guesses'].items():
        for v, n in m.items():
            out.enum_values.setdefault(int(h, 16), {}).setdefault(int(v), n + '?')
    for h, m in d['labels'].items():
        for v, n in m.items():
            out.enum_values.setdefault(int(h, 16), {}).setdefault(int(v), n)
    return out


def decoded(datalib: Path, only=None, cache=True, enum_map=None):
    """Decode every dl_bin in a datalib directory with its own typelib. Cached beside it in <dir>-decoded/
    (not when enum_map is given)."""
    tl = TypeLib.load(datalib / 'dl_library.dl_typelib')
    book = with_guesses(NameBook.for_typelib(tl), tl, datalib)
    dec = Decoder(tl, book, enum_map=enum_map)
    if enum_map:
        cache = False
    cdir = datalib.parent / (datalib.name + '-decoded')
    for p in datalib_files(datalib, only):
        sha = hashlib.sha1(p.read_bytes()).hexdigest()[:16]
        cp = cdir / ('%s.%s.%s.json.gz' % (p.stem, sha, book_tag(book)))
        if cache and cp.exists():
            with gzip.open(cp, 'rt', encoding='utf-8') as f:
                yield p.stem, json.load(f)
            continue
        val = dec.file(p)
        if cache:
            cdir.mkdir(parents=True, exist_ok=True)
            for old in cdir.glob('%s.*.json.gz' % p.stem):
                old.unlink()
            with gzip.open(cp, 'wt', encoding='utf-8') as f:
                json.dump(val, f, separators=(',', ':'))
        yield p.stem, val


def book_tag(book: NameBook):
    return hashlib.sha1(json.dumps(book.to_json(), sort_keys=True).encode()).hexdigest()[:8]


# ---------------------------------------------------------------------------------------------------------------
# Diff


KEY_HINT = re.compile(r'^(id|name|key|type|entity|resource|path|unit)$|_(id|name|hash|key|type)$')


def pick_key(a, b):
    """A field that identifies elements of two lists of structs: scalar, unique within each list, and shared by at
    least half of the shorter list. ID-like names are tried first. None when there is no such field."""
    if len(a) < 2 and len(b) < 2:
        return None
    if not all(isinstance(x, dict) for x in a) or not all(isinstance(x, dict) for x in b):
        return None
    fields = list((a or b)[0].keys())
    order = sorted(range(len(fields)), key=lambda i: (0 if KEY_HINT.search(fields[i]) else 1, i))
    for i in order:
        f = fields[i]
        va, vb = [x.get(f) for x in a], [x.get(f) for x in b]
        if any(isinstance(v, bool) or not isinstance(v, (str, int)) for v in va + vb):
            continue
        sa, sb = set(va), set(vb)
        if len(sa) != len(va) or len(sb) != len(vb):
            continue
        if len(sa & sb) < 0.5 * min(len(sa), len(sb)):
            continue
        return f
    return None


def digest(x):
    return hashlib.blake2b(json.dumps(x, sort_keys=True).encode(), digest_size=12).digest()


def list_diff(a, b, path, out, limit):
    key = pick_key(a, b)
    if key is not None:
        ia = {x[key]: x for x in a}
        ib = {x[key]: x for x in b}
        # a record that is identical apart from its key was renumbered or (un)named, not removed and added
        def body(x):
            return digest({f: v for f, v in x.items() if f != key})
        gone = [k for k in ia if k not in ib]
        new = [k for k in ib if k not in ia]
        by_body = {}
        for k in new:
            by_body.setdefault(body(ib[k]), []).append(k)
        renamed = {}
        for k in gone:
            cands = by_body.get(body(ia[k]))
            if cands and len(cands) == 1:
                renamed[k] = cands.pop()
        moved_to = set(renamed.values())
        for k in list(ia.keys()) + [k for k in ib.keys() if k not in ia]:
            label = '%s[%s=%s]' % (path, key, k)
            if k in renamed:
                out.append((label + '.@key', k, '%s (record identical)' % renamed[k]))
            elif k in moved_to:
                continue
            elif k not in ib:
                out.append((label, ia[k], '<removed>'))
            elif k not in ia:
                out.append((label, '<added>', ib[k]))
            elif ia[k] != ib[k]:
                walk_diff(ia[k], ib[k], label, out, limit)
        return
    if len(a) == len(b):
        for i in range(len(a)):
            if a[i] != b[i]:
                walk_diff(a[i], b[i], '%s[%d]' % (path, i), out, limit)
        return
    # different lengths, no key: align by content so an insertion does not shift every later element
    import difflib
    out.append((path + '.#len', len(a), len(b)))
    da, db = [digest(x) for x in a], [digest(x) for x in b]
    lo = 0
    while lo < len(da) and lo < len(db) and da[lo] == db[lo]:
        lo += 1
    hi = 0
    while hi < len(da) - lo and hi < len(db) - lo and da[-1 - hi] == db[-1 - hi]:
        hi += 1
    ma, mb = da[lo:len(da) - hi], db[lo:len(db) - hi]
    if len(ma) * len(mb) > 4_000_000:  # too big to align (quadratic): pair up by position
        ops = [('replace', lo, len(da) - hi, lo, len(db) - hi)]
    else:
        ops = [(op, i1 + lo, i2 + lo, j1 + lo, j2 + lo)
               for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ma, mb, autojunk=False).get_opcodes()]
    for op, i1, i2, j1, j2 in ops:
        if op == 'equal':
            continue
        n = min(i2 - i1, j2 - j1)
        for k in range(n):
            walk_diff(a[i1 + k], b[j1 + k], '%s[%d]' % (path, j1 + k), out, limit)
        for k in range(i1 + n, i2):
            out.append(('%s[old %d]' % (path, k), a[k], '<removed>'))
        for k in range(j1 + n, j2):
            out.append(('%s[%d]' % (path, k), '<added>', b[k]))


def walk_diff(a, b, path, out, limit):
    if len(out) >= limit:
        return
    if type(a) != type(b) and not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
        out.append((path, a, b)); return
    if isinstance(a, dict):
        for k in list(a.keys()) + [k for k in b.keys() if k not in a]:
            if k not in b:
                out.append((path + '.' + k, a[k], '<removed>'))
            elif k not in a:
                out.append((path + '.' + k, '<added>', b[k]))
            elif a[k] != b[k]:
                walk_diff(a[k], b[k], path + '.' + k, out, limit)
    elif isinstance(a, list):
        list_diff(a, b, path, out, limit)
    elif a != b:
        out.append((path, a, b))


def instances(recs):
    """A file's instances as diffable structs (the type travels with each one)."""
    out = []
    for r in recs:
        v = r['value']
        out.append(dict({'@type': r['type']}, **v) if isinstance(v, dict) else {'@type': r['type'], '@value': v})
    return out


def diff_dirs(old: Path, new: Path, only=None, limit=200000, collapse=True, schema=True):
    """Field-level changes between two datalib directories (only files whose bytes differ are decoded). With
    schema, typelib layout changes come first as @schema rows; with collapse, lookup tables are one row each."""
    changed = []
    for p in datalib_files(new, only):
        q = old / p.name
        if not q.exists():
            changed.append((p.stem, '<file added>', None, None)); continue
        if q.read_bytes() != p.read_bytes():
            changed.append((p.stem, None, None, None))
    names = [c[0] for c in changed if c[1] is None]
    rows = schema_diff(old, new) if schema and not only else []
    if not names:
        return rows
    # Enum values get inserted mid-enum between builds: decode the old build in the new build's numbering.
    ta, tb = TypeLib.load(old / 'dl_library.dl_typelib'), TypeLib.load(new / 'dl_library.dl_typelib')
    emap = enum_translation(ta, tb) if ta.sha1 != tb.sha1 else None
    oa = dict(decoded(old, names, enum_map=emap))
    nb = dict(decoded(new, names))
    for stem in names:
        a, b = instances(oa.get(stem, [])), instances(nb.get(stem, []))
        out = []
        if len(a) == 1 and len(b) == 1:
            walk_diff(a[0], b[0], stem, out, limit)
        else:
            list_diff(a, b, stem, out, limit)
        if not out:
            out.append((stem, '<bytes differ>', '<no decoded field differs>'))
        rows.extend(collapse_internal(out) if collapse else out)
    return rows


# Lookup structures that reshuffle whenever anything is added: hash maps, reverse lookups, the entity settings'
# component index lists, and generated_entity_deltas (a byte-level delta blob over component records).
INTERNAL_PATH = re.compile(r'^generated_entity_deltas\.\w+|^.*?\.(?:hashmap|reverse_lookup|hash_map)(?=\[|$)'
                           r'|^generated_entities\[[^\]]*\]\.settings(?=\[|$)')


def collapse_internal(rows):
    out, counts, order = [], {}, []
    for row in rows:
        m = INTERNAL_PATH.match(row[0])
        if not m:
            out.append(row); continue
        k = m.group(0)
        if k not in counts:
            counts[k] = 0
            order.append((len(out), k))
            out.append(None)
        counts[k] += 1
    for i, k in order:
        out[i] = (k, '<lookup table>', '%d entries differ' % counts[k])
    return out


def enum_translation(ta: TypeLib, tb: TypeLib):
    """{enum hash: {old value: new value}} for enums whose values were renumbered between two typelibs. Values are
    aligned in order: equal names match, otherwise equal name lengths (unnamed values), the same number scoring a
    bonus."""
    ba, bb = NameBook.for_typelib(ta), NameBook.for_typelib(tb)
    out = {}
    for h, ea in ta.enums.items():
        eb = tb.enums.get(h)
        if eb is None:
            continue
        A, B = sorted(ea.values), sorted(eb.values)
        na, nb = ba.enum_values.get(h, {}), bb.enum_values.get(h, {})

        def sc(i, j, A=A, B=B, na=na, nb=nb):
            (va, la, _), (vb, lb, _) = A[i], B[j]
            xa, xb = na.get(va), nb.get(vb)
            if xa and xb:
                return 4 if xa == xb else None
            if la != lb:
                return None
            return 2.5 if va == vb else 2
        m = {}
        res = align(A, B, sc)
        amb = ambiguous(res, sc)
        for i, j in enumerate(res):
            if j is not None and i not in amb:
                m[A[i][0]] = B[j][0]
        if any(k != v for k, v in m.items()) or len(m) < len(A):
            out[h] = m
    return out


def schema_diff(old: Path, new: Path):
    """Type layout changes between two builds' typelibs (members matched by name, else by offset and length)."""
    ta, tb = TypeLib.load(old / 'dl_library.dl_typelib'), TypeLib.load(new / 'dl_library.dl_typelib')
    if ta.sha1 == tb.sha1:
        return []
    ba, bb = NameBook.for_typelib(ta), NameBook.for_typelib(tb)
    rows = []

    def tname(h):
        return bb.types.get(h) or ba.types.get(h) or '%08x' % h

    def mkey(m, s):
        return s[0] if s else ('unk', m.offset, m.name_len)

    for h in sorted(ta.types.keys() | tb.types.keys(), key=tname):
        p = '@schema.' + tname(h)
        if h not in tb.types:
            rows.append((p, 'type', '<removed>')); continue
        if h not in ta.types:
            rows.append((p, '<added>', 'type size 0x%x, %d members' % (tb.types[h].size, len(tb.types[h].members))))
            continue
        x, y = ta.types[h], tb.types[h]
        if x.size != y.size:
            rows.append((p + '.@size', '0x%x' % x.size, '0x%x' % y.size))
        ma = {mkey(m, s): m for m, s in zip(x.members, ba.members.get(h, []))}
        mb = {mkey(m, s): m for m, s in zip(y.members, bb.members.get(h, []))}

        def desc(m):
            return '+0x%x %s %s %s' % (m.offset, m.atom, m.storage, tname(m.type_id) if m.type_id else '')
        for k in list(ma) + [k for k in mb if k not in ma]:
            label = '%s.%s' % (p, k if isinstance(k, str) else 'unk_%x_l%d' % (k[1], k[2]))
            if k not in mb:
                rows.append((label, desc(ma[k]).strip(), '<removed>'))
            elif k not in ma:
                rows.append((label, '<added>', desc(mb[k]).strip()))
            else:
                a, b = ma[k], mb[k]
                if (a.atom, a.storage, a.type_id, a.size) != (b.atom, b.storage, b.type_id, b.size):
                    rows.append((label, desc(a).strip(), desc(b).strip()))
                elif a.offset != b.offset:
                    rows.append((label + '.@offset', '0x%x' % a.offset, '0x%x' % b.offset))
    return rows


def fmt(v, width=200):
    s = v if isinstance(v, str) else json.dumps(v, separators=(',', ':'))
    return s if len(s) <= width else s[:width] + '...'


# ---------------------------------------------------------------------------------------------------------------
# CLI


def cmd_names(args):
    tl = TypeLib.load(Path(args.datalib) / 'dl_library.dl_typelib')
    book = NameBook.for_typelib(tl, rebuild=args.rebuild)
    if args.type:
        want = args.type
        hits = [h for h, n in book.types.items() if n == want] or ([int(want, 16)] if re.fullmatch(r'[0-9a-f]{1,8}', want) else [])
        for h in hits:
            t = tl.types[h]
            print('%s  %08x  size 0x%x  %d members' % (book.types.get(h, '?'), h, t.size, len(t.members)))
            for m, s in zip(t.members, book.members.get(h, [])):
                tn = book.types.get(m.type_id) or book.enums.get(m.type_id) or ('%08x' % m.type_id if m.type_id else '')
                print('  +0x%04x %-12s %-11s %-28s l=%-3d %-36s %s' % (
                    m.offset, m.atom, m.storage, tn, m.name_len, s[0] if s else '-', s[1] if s else ''))
        return
    tot = named = 0
    by_src = {}
    for h, t in tl.types.items():
        for s in book.members.get(h, []):
            tot += 1
            if s:
                named += 1
                k = s[1].split(':')[0]
                by_src[k] = by_src.get(k, 0) + 1
    en = sum(len(e.values) for e in tl.enums.values())
    env = sum(len(v) for v in book.enum_values.values())
    print('typelib %s: %d types (%d named), %d enums (%d named)' % (
        tl.sha1[:12], len(tl.types), len(book.types), len(tl.enums), len(book.enums)))
    print('members: %d / %d named (%.1f%%)  by source: %s' % (named, tot, 100.0 * named / max(tot, 1), by_src))
    print('enum values: %d / %d named (%.1f%%)' % (env, en, 100.0 * env / max(en, 1)))
    full = with_guesses(book, tl, Path(args.datalib))
    if full is not book:
        k = collections.Counter('label' if n.startswith('~') else 'guess' if n.endswith('?') else 'name'
                                for v in full.enum_values.values() for n in v.values())
        print('  with data-link guesses (?) and labels (~): %d / %d (%.1f%%) %s' % (
            sum(k.values()), en, 100.0 * sum(k.values()) / max(en, 1), dict(k)))


def cmd_guess(args):
    d = Path(args.datalib)
    tl = TypeLib.load(d / 'dl_library.dl_typelib')
    book = NameBook.for_typelib(tl)
    if args.holdout:
        rng = random.Random(args.seed)
        hide = {}
        for h, vals in book.enum_values.items():
            ks = sorted(vals)
            if len(ks) >= 10:
                hide[h] = set(rng.sample(ks, max(1, int(len(ks) * args.holdout))))
        g, rules = guess_enum_values(d, tl, book, hide=hide)
        right = wrong = 0
        for h, m in g.items():
            for v, n in m.items():
                if v in hide.get(h, ()):
                    truth = book.enum_values[h][v].rstrip('?')
                    if n.lower() == truth.lower():
                        right += 1
                    else:
                        wrong += 1
                        print('  wrong: %s (truth %s)' % (n, truth))
        hidden = sum(len(x) for x in hide.values())
        print('held-out %.0f%%: %d hidden names, %d guessed back right, %d wrong' % (
            100 * args.holdout, hidden, right, wrong))
        return
    g, rules = guess_enum_values(d, tl, book)
    for r in rules:
        if r[0] == 'entity':
            _, comp, path, e, g1, g2, isbase, right, tot = r
            print('rule %-28s %-36s %-16s %r + <entity %s> + %r  %d/%d' % (
                comp, path, book.enums.get(e, '%08x' % e), g1, 'file' if isbase else 'folder', g2, right, tot))
        else:
            _, ea, fa, eb, fb, glue, right, tot = r
            print('rule %s.%s -> %s.%s: %r + suffix  %d/%d' % (
                book.enums.get(ea), fa, book.enums.get(eb), fb, glue, right, tot))
    print('%d guesses:' % sum(len(x) for x in g.values()))
    for h, m in sorted(g.items(), key=lambda x: -len(x[1])):
        print('  %-24s %4d  %s' % (book.enums.get(h, '%08x' % h), len(m), ', '.join(list(m.values())[:args.show])))


def cmd_decode(args):
    d = Path(args.datalib)
    out = Path(args.out) if args.out else None
    for stem, val in decoded(d, args.file or None, cache=not args.no_cache):
        if out:
            out.mkdir(parents=True, exist_ok=True)
            (out / (stem + '.json')).write_text(json.dumps(val, indent=1), encoding='utf-8')
        print('%-55s %d instance(s)' % (stem, len(val)))


def cmd_diff(args):
    rows = diff_dirs(Path(args.old), Path(args.new), args.file or None, collapse=not args.raw)
    lines = ['%s\t%s\t%s' % (p, fmt(a, 10 ** 6), fmt(b, 10 ** 6)) for p, a, b in rows]
    if args.out:
        Path(args.out).write_text('path\told\tnew\n' + '\n'.join(lines) + '\n', encoding='utf-8')
        print('%d changed fields -> %s' % (len(rows), args.out))
    for p, a, b in rows[:args.show]:
        print('%s: %s -> %s' % (p, fmt(a), fmt(b)))
    if len(rows) > args.show:
        print('... %d more' % (len(rows) - args.show))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('names', help='name coverage, or one type\'s members')
    p.add_argument('--datalib', required=True)
    p.add_argument('--type')
    p.add_argument('--rebuild', action='store_true')
    p.set_defaults(fn=cmd_names)
    p = sub.add_parser('decode', help='decode dl_bin files to JSON')
    p.add_argument('--datalib', required=True)
    p.add_argument('--out')
    p.add_argument('--file', action='append')
    p.add_argument('--no-cache', action='store_true')
    p.set_defaults(fn=cmd_decode)
    p = sub.add_parser('guess', help='enum value guesses from data links (and a held-out test)')
    p.add_argument('--datalib', required=True)
    p.add_argument('--holdout', type=float, default=0.0, help='hide this share of known names and guess them back')
    p.add_argument('--seed', type=int, default=1)
    p.add_argument('--show', type=int, default=4)
    p.set_defaults(fn=cmd_guess)
    p = sub.add_parser('diff', help='field-level diff of two datalib directories')
    p.add_argument('--old', required=True)
    p.add_argument('--new', required=True)
    p.add_argument('--file', action='append')
    p.add_argument('--out')
    p.add_argument('--show', type=int, default=60)
    p.add_argument('--raw', action='store_true', help='do not collapse lookup tables')
    p.set_defaults(fn=cmd_diff)
    args = ap.parse_args()
    args.fn(args)


if __name__ == '__main__':
    main()
