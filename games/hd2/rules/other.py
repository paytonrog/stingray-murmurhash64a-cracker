#!/usr/bin/env python3
"""Name rules for the "other" group: levels, stamp packages, terrain units (unit + physics + material).

Usage:
  python other.py extract   # build work/hd2/context/other/ (stamp-like string tokens) from the strings dumps
  python other.py gen       # print candidate names (full 64-bit paths), one per line
  python other.py gen-batch <file>  # the same candidates as products for `namehash batch` (used by gpuloop)
  python other.py groups    # thin-crack location/satellite group ids -> context/other/group_names.tsv (G1)
  python other.py big       # write part files for the product searches and print the namehash commands

Stamp structure:
  * archive id = murmur64(package name). Each stamp package packages/generated/stamps/<stamp> holds exactly one level.
    The faction variants .../<stamp>/{bugs,cyborg,illuminate} hold none.
  * the level is   content/<root>/stamps/<group>/<category>/<stamp>
      root      env_shared | env_cyborg | env_bugs | env_illuminate | planet_<biome>
      group     world | locations | location   (location only on a few planets)
      category  a word or its plural taken from the stamp name (war, exploration, extraction, satellites, caches,
                crossings, city, mountains, dunes, ...). Every mission stamp is under locations/objectives.
  * each level has a terrain unit:  <level dir>/terrain_units/<level leaf>. The unit, the physics and the material
    share this name (material 176 B, physics 140 B).

Rules ("hits" = new names against the targets when the rule was first run):
  R1 stamp-dir placement: every known stamp name (package leaves, leaves found in stamp dirs) x every known stamp dir.
     Stamps not yet placed also go to content/<root>/stamps/<group>/<forms of the stamp's tokens>/.
     Recall on named data: 462 of the 489 named stamp packages that hold a level (94.5%). ~930 levels found.
  R2 terrain unit per level: <dir>/terrain_units/<leaf> for every known name in a stamp dir or under content/levels.
     1 candidate per level. 930 of 932 levels hit, each giving unit + physics + material.
  R3 stamp package from a stamp name: packages/generated/stamps/<stamp>[/bugs|/cyborg|/illuminate|...].
     ~150 hits. City and biome stamps have no package of their own.
  R4 number/stem sweep: every stamp dir x every real stamp stem x _01.._30; crossed stems (prefix of one stamp x
     body of another) only in the dirs holding a level with that body or prefix.
  R5 name grammars (small vocab here; the large vocab is in `big`):
     satellites  <pf>_sat_<noun>[_<N>m]_NN in */stamps/locations/satellites      (108 hits, 179M at 50k nouns)
     objectives  <pf>_<type>_<noun>[_city|_colony]_NN in locations/objectives    (104 new stamps, 260M)
     biome world <biome>_<w>[_<size>]_NN in content/planet_*/stamps/world/<forms(w)>  (~150 hits, 875M)
  R6 strings-tail placement: every string token ending in _N/_NN, with all of its tail-suffixes (the dump truncates
     names: 'y_city_generic_16x8m_01') and with cy_/il_/bug_/se_/gen_/colony_/city_ added. Each one is placed in
     every stamp dir and in <root>/stamps/<group>/<forms of its words>/. 266M candidates, 176 new.
     Runs as a `big` job (strtail, strtail_cats) with tokens rebuilt every run (stamp_tokens: string dumps,
     cache refreshed when they change, + bare index names), so only new tokens / dirs cost GPU time.
  big cyfac_word / cyfac_2tok: cyborg-factory biome stamps in a new folder (big_cyborg_factory).

Seed rules (gen_seeds2):
  S3 space-planet packages: packages/content/[hologram_]space_planet_<words of the planet setup>_01 (planet_data's
     mission_planet_unit_package). 21 names.
  S4 stratagem videos: content/videos/stratagems/<Title_Case name> (+ content/videos/ship_small/<name>). ~17 names.
  G1 group names (`python other.py groups`, after `extract` decoded the level-generation tables into
     context/other/dl/): location/satellite group ids are thin32 of a name; 1-stamp groups are named after their
     stamp (45/45 named ones), multi-stamp groups e.g. outpost_bug_easy, satellites_cy_infiltration_weapons,
     extraction_zone_rift. `groups` thin-cracks them into context/other/group_names.tsv; gen places leaf names in
     every stamp dir + package, and expands satellites_<x> / outpost_<f>_<d> into leaf grammars.
     Yield: bug_{hiveworld,cave}_exploration_*_cache_0N, cy_world_exploration_small_01,
     cy_sat_infiltration_weapons_0N (~50 names incl. terrain units and packages).
  T1/T2 physics tails (gen_tails; `extract` writes context/physics_tails.tsv from a physics dump: +0x20 holds the
     last 23 chars of the source path; a terrain unit's physics has the terrain unit's hash = the stamp leaf):
     [<prefix>_]<completed first word><rest of tail> in every stamp dir's terrain_units/ + package; every known
     terrain unit -> its level, package, _mat0, _hmap. Only unresolved tails are used (~160M lines at 863 tails).
     Seeded the folders locations/outposts/{bug,cyborg,illuminate}, locations/camps/cyborg,
     world/city_factory, world/city/roads, world/city_{bug,cyborg,illuminate}, planet blocker/lava/iceberg folders;
     ~2,000 names over the rounds (levels + terrain unit/physics/material + _mat0/_hmap + packages).
  The new level dir content/env_shared/stamps/locations/objectives/cyborgs (cy_world_*) is picked up by R1-R6
  automatically because it holds known levels.

Structure rules, all in gen_structure():
  V1 localized VO packages: packages/generated/localization/<lang>/<x>_vo for 15 languages, x = soldier_male1,
     soldier_female1/2, purist, hotshot, ship, base_faction, seaf_faction, mission_tutorial, and every known
     packages/content/<mission> leaf (gen_extract_civilians_vo); plus cutscene_localization. 126 names
     (seed: 'ship' from the Ship_Hub bank, found by a 2.1G root x lang x bank-word product).
  V2 shading-environment entities of planets (generated_planet_data / generated_environment_settings):
     content/<planet>/assets/shading_environments/shading_env_<planet package leaf minus 'planets/'>,
     content/env_shared_<biome>/assets/shading_environments/shading_env_<biome>_<variant>,
     .../color_grading/<planet>_<variant>_{day,night,sunset}, .../asset_grading/<planet>_<variant>_asset_grading,
     content/env_shared_<biome>/assets/shading_environments/grading_<biome>_{day,night,sunset}. ~160 entities.
  V3 vista levels (generated_region_settings variants[].vista_path): content/levels/vistas/<biome or planet>_vista
     [_<word>][_NN] (arctic_vista_island_01, planet_forest_moor_vista_cities); units: gen_vista_units.
  V4 planet-override level pairs (generated_planet_override_settings, type level): base <cat>/<leaf> <->
     variation_<v>/[<cat>/]<leaf with _<v> inserted> (both directions); found world/mountains_blocker/ and
     planet_forest_swamp/stamps/variation_haunted/ (no 'world' level). Followed by R2 + _mat0/_hmap.

B1 gen_biome_terrain_units = objective stamps that swap terrain per biome keep
their terrain units in <dir>/terrain_units/{arctic,desert,forest}/<leaf> (+ _mat0 there; _hmap stays in
terrain_units/), packages packages/generated/stamps/<leaf>/{arctic,desert,forest,cyborg}; such a level references
3 terrain units + desert_terrain/forest_terrain/arctic_terrain. cy_objective_convoy_assault_start_01,
gen_objective_locate_escape_pod_satellite_01.
B2 gen_stamps2_families: families solved from terrain-unit physics tails (gpusolve -ends with the
tail as the known ending; gpuprod dir x head x (word completion + tail)); see its docstring.

U1 gen_unit_tails = unit physics tails placed in every known folder (+ a
folder level from the tail's fragment; U1b: cut first word completed as in T1, big job unit_cut over every known folder);
No rule for weather_settings record ids (W1): they are not resources, never in targets. Also: DestructionHashMap index = sorted rank of the unit path (case-insensitive, '_' after
letters), so unnamed units lie between named neighbours; ~190 referenced units are NOT in the install (no
targets.tsv entry) but can still be named against a target file built from the table.
"""
import os as _os, sys as _sys  # noqa: E401
_d = _os.path.dirname(_os.path.abspath(__file__))
while not _os.path.isfile(_os.path.join(_d, 'loop', 'paths.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'loop'))
import paths  # noqa: E402
import collections
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import Emit  # noqa: E402

# ---- paths (one place) -------------------------------------------------------------------------------------------
ROOT = paths.ROOT
WORK = paths.WORK
CTX = os.path.join(WORK, 'context', 'other')
BIG = os.path.join(WORK, 'patterns', 'other', 'big')
NAME_FILES = [paths.PUBLIC_NAMES,
              paths.CRACKED]
STRING_FILES = [os.path.join(WORK, f) for f in ('strings.txt', 'strings_more.txt', 'extra_strings.txt')]
NAMEHASH = paths.NAMEHASH
TARGETS = paths.TARGETS

PF = ['gen', 'se', 'bug', 'cy', 'il', 'colony', 'city']
FACTIONS = ['', '/bugs', '/cyborg', '/illuminate', '/arctic', '/desert', '/forest', '/cyborgs', '/automaton',
            '/terminid', '/superearth', '/super_earth']
GROUPS = ['world', 'locations', 'location']
EXTRA_PLANETS = ['planet_desert_oasis', 'planet_forest_coniferous', 'planet_desert_rocky', 'planet_desert_savanna',
                 'planet_forest_swamp', 'planet_desert_mesa', 'planet_forest_jungle', 'planet_arctic_tundra',
                 'planet_desert_acid', 'planet_desert_mineral', 'planet_desert_moon', 'planet_forest_spiky',
                 'planet_homeworld_superearth']
NL = '\n'
TOKEN = re.compile(r'[a-z0-9]+')
# folders inside a stamp dir that hold no levels (checked against the snapshot's types on build 26568081: every named
# stamp-dir name outside these is a level)
NON_LEVEL_DIRS = {'terrain_units', 'textures', 'materials', 'material', 'vfx', 'hazards', 'damage_volume'}


def known_names():
    out = set()
    for fn in NAME_FILES:
        if not os.path.exists(fn):
            continue
        for line in open(fn, encoding='utf-8', errors='replace'):
            p = line.rstrip('\n').split('\t')
            if len(p) >= 3 and p[0] == 'murmur64':
                out.add(p[2])
    return sorted(out)   # a list in a fixed order: the rules iterate it, and set order changes with the hash seed


def forms(w):
    o = {w, w + 's'}
    if w.endswith('y'):
        o.add(w[:-1] + 'ies')
    if w.endswith(('s', 'x', 'h')):
        o.add(w + 'es')
    return o


def vocab(names, nu, nb, nt=0):
    uni, bi, tri = collections.Counter(), collections.Counter(), collections.Counter()
    for n in names:
        for part in n.split('/'):
            t = [x for x in part.split('_') if x]
            if not all(TOKEN.fullmatch(x) for x in t):
                continue
            for x in t:
                if not x.isdigit() and len(x) < 20:
                    uni[x] += 1
            for i in range(len(t) - 1):
                if not t[i].isdigit() and not t[i + 1].isdigit():
                    bi[t[i] + '_' + t[i + 1]] += 1
            for i in range(len(t) - 2):
                if not any(x.isdigit() for x in t[i:i + 3]):
                    tri['_'.join(t[i:i + 3])] += 1
    # ties sorted by word: Counter.most_common breaks them in set (hash) order, so the cut-off words would change from
    # run to run and every big job using vocab() would look new to gpuloop's delta step each round
    def top(cn, k):
        return [w for w, _ in sorted(cn.items(), key=lambda x: (-x[1], x[0]))[:k]] if k else []
    return top(uni, nu) + top(bi, nb) + top(tri, nt)


class Ctx:
    """What the rules need from the current known names."""
    def __init__(self):
        self.names = known_names()
        self.stamps = set()      # stamp leaves
        self.dirs = set()        # content/<root>/stamps/<group>/<category>
        self.levels = set()      # names in stamp dirs (levels; terrain units excluded)
        self.tops = set()        # content/<top>
        for n in self.names:
            p = n.split('/')
            if len(p) > 1 and p[0] == 'content':
                self.tops.add(p[1])
            if n.startswith('packages/generated/stamps/') and len(p) >= 4:
                self.stamps.add(p[3])
            elif (len(p) >= 5 and p[0] == 'content' and p[2] == 'stamps'
                  and not NON_LEVEL_DIRS.intersection(p[3:-1])):
                # >= 5: planet_forest_swamp keeps its levels in stamps/<cat>/<leaf> (no world/ group, 37 levels);
                # NON_LEVEL_DIRS: units/textures inside stamp folders (city_factory/{vfx,hazards,damage_volume})
                self.dirs.add('/'.join(p[:-1]))
                self.stamps.add(p[-1])
                self.levels.add(n)
            elif (len(p) == 3 and p[:2] == ['content', 'levels']) or (len(p) == 4 and p[:3] == ['content', 'levels',
                                                                                                 'vistas']):
                self.levels.add(n)
        self.tops = sorted(t for t in self.tops if t.startswith(('env_', 'planet_'))) + EXTRA_PLANETS
        self.tops = sorted(set(self.tops))
        self.stamps = {s for s in self.stamps if re.fullmatch(r'[A-Za-z0-9_]+', s)}
        self.placed = {n.rsplit('/', 1)[1] for n in self.levels}

    def stems(self):
        stems, prefixes, bodies = set(), set(PF), set()
        for st in self.stamps:
            s = re.sub(r'_\d+(_city)?$', '', st)
            stems.add(s)
            p = s.split('_')
            prefixes.add(p[0])
            bodies.add('_'.join(p[1:]))
        out = set(stems)
        for p in prefixes:
            for b in bodies:
                if b:
                    out.add(p + '_' + b)
        return out


def stamp_cats(st):
    words = [x for x in st.split('_') if not re.fullmatch(r'\d+m?|\d+x\d+m?', x)]
    cats = set()
    for x in words[:4]:
        cats |= forms(x)
    for i in range(min(len(words), 4) - 1):
        cats |= forms(words[i] + '_' + words[i + 1])
    cats |= {'objectives', 'satellites', 'caches', 'crossings'}
    return cats


def chunks(it, n=50_000):
    """Lists of up to n items of an iterable (keeps product parts small)."""
    buf = []
    for x in it:
        buf.append(x)
        if len(buf) >= n:
            yield buf
            buf = []
    if buf:
        yield buf


def gen(E=None):
    """Every rule's candidates into E (an Emit; default: text lines on stdout)."""
    own = E is None
    if own:
        E = Emit()
    c = Ctx()
    dirs = sorted(c.dirs)
    dsl = [d + '/' for d in dirs]
    nums = ['_%02d' % i for i in range(1, 31)]
    # R1 placement: every stamp in every stamp dir; unplaced stamps also in <top>/stamps/<group>/<cat>/
    stamps = sorted(c.stamps)
    E.product(dsl, stamps)
    E.product([f'content/{t}/stamps/{g}/' for t in c.tops for g in GROUPS],
              [f'{k}/{st}' for st in stamps if st not in c.placed for k in sorted(stamp_cats(st))])
    # R2 terrain units
    E.lines(f'{d}/terrain_units/{leaf}' for d, leaf in (lv.rsplit('/', 1) for lv in sorted(c.levels)))
    # R3 packages
    E.product([f'packages/generated/stamps/{st}' for st in stamps], FACTIONS)
    # R4 stem x number sweep (dirs and packages)
    # a real stem goes to every stamp dir; a crossed stem (prefix of one stamp x body of another) only to the dirs
    # holding a level with its body or its prefix. 6.8M lines (crossed stems in every dir: 85.8M); family holdout
    # (drop all stamps of one stem, rebuild <dir>/<stem>_NN): 187 of the 193 level dirs the full sweep rebuilds.
    stems = sorted(c.stems())
    real = {re.sub(r'_\d+(_city)?$', '', st) for st in c.stamps}
    bdirs, pdirs = collections.defaultdict(set), collections.defaultdict(set)
    for lv in c.levels:
        if '/stamps/' in lv:
            d, leaf = lv.rsplit('/', 1)
            p = re.sub(r'_\d+(_city)?$', '', leaf).split('_')
            bdirs['_'.join(p[1:])].add(d)
            pdirs[p[0]].add(d)
    E.product(dsl, sorted(real), [''] + nums)
    per_dir = collections.defaultdict(list)
    for s in stems:
        if s not in real:
            p = s.split('_')
            for d in bdirs.get('_'.join(p[1:]), set()) | pdirs.get(p[0], set()):
                per_dir[d].append(s)
    for d in sorted(per_dir):
        E.product(d + '/', per_dir[d], [''] + nums)
    E.product([f'packages/generated/stamps/{s}' for s in stems], nums[:12])
    # R5 grammars (small vocab)
    nouns = vocab(c.names, 6000, 6000)
    satd = sorted({d for d in dirs if d.endswith('/locations/satellites')}
                  | {f'content/env_{x}/stamps/locations/satellites' for x in ('shared', 'cyborg', 'bugs', 'illuminate')})
    sizes = [''] + ['_%dm' % i for i in (2, 4, 8, 10, 12, 16, 20, 24, 32)]
    E.product([f'{d}/{p}_sat_' for d in satd for p in PF], nouns, sizes, nums[:8])
    obj = 'content/env_shared/stamps/locations/objectives'
    types = ['', 'prime_', 'sub_', 'tac_', 'city_', 'colony_', 'cave_', 'world_', 'camp_', 'outpost_', 'unlock_',
             'destroy_', 'defend_', 'objective_']
    E.product([f'{obj}/{p}_{t}' for p in PF for t in types], nouns, ['', '_city', '_colony'], nums[:6])
    words = vocab(c.names, 2500, 0)
    for t in c.tops:
        if not t.startswith('planet_'):
            continue
        bio = set(t.split('_')[1:]) | {t.split('_')[-1]}
        E.product([f'content/{t}/stamps/world/{k}/{b}_{w}' for w in words for k in sorted(forms(w)) for b in sorted(bio)],
                  ['', '_8m', '_16m'], nums[:6])
    # S3-S4 (seed rules)
    gen_seeds2(c, E)
    gen_groups(c, E)
    gen_tails(c, E)
    gen_structure(c, E)
    gen_unit_tails(c, E)
    gen_stamp_proxies(c, E)
    gen_biome_terrain_units(c, E)
    gen_stamps2_families(c, E)
    gen_placement(c, E)
    gen_packages2(c, E)
    gen_prefabs(c, E)
    # R6 strings-tail placement is a `big` job (194M lines a round in the stream; as a big job only the new tokens /
    # dirs run), see big() (6)
    if own:
        E.close()


STAMP_TOK = re.compile(r'[a-z][a-z0-9_]{3,80}')


def stamp_tail_cands(raw):
    """R6 tokens from stamp-like strings ending in _N/_NN: every tail-suffix of >= 6 chars (the dumps cut names at
    the front) and each with a PF prefix."""
    cand = set()
    for t in raw:
        p = t.split('_')
        for i in range(len(p) - 1):
            s = '_'.join(p[i:])
            if len(s) < 6:
                continue
            cand.add(s)
            for pf in PF:
                cand.add(pf + '_' + s)
    return cand


def strings_stamp_tokens():
    """The strings-dump part of R6, cached in context/other/stamp_tokens.txt and rebuilt whenever a string file is
    newer than the cache (the loop never runs `extract`, so a cache written only there would go stale)."""
    tfile = os.path.join(CTX, 'stamp_tokens.txt')
    srcs = [fn for fn in STRING_FILES if os.path.exists(fn)]
    if os.path.exists(tfile) and all(os.path.getmtime(fn) <= os.path.getmtime(tfile) for fn in srcs):
        return {x for x in (line.strip() for line in open(tfile, encoding='utf-8')) if x}
    raw = set()
    for fn in srcs:
        for line in open(fn, encoding='utf-8', errors='ignore'):
            if '_' not in line:
                continue
            for m in STAMP_TOK.findall(line):
                if re.search(r'_\d{1,2}$', m):
                    raw.add(m)
    cand = stamp_tail_cands(raw)
    os.makedirs(CTX, exist_ok=True)
    tmp = tfile + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write('\n'.join(sorted(cand)) + '\n')
    os.replace(tmp, tfile)
    return cand


def stamp_tokens(c):
    """R6 tokens, live: the strings dumps (cache refreshed when they change) + bare index names (n32 / string values
    without '/') ending in _N/_NN. Known stamp names are left out (R1 places those already)."""
    toks = strings_stamp_tokens()
    bare = set()
    for fn in NAME_FILES:
        if not os.path.exists(fn):
            continue
        for line in open(fn, encoding='utf-8', errors='replace'):
            p = line.rstrip('\n').split('\t')
            if len(p) >= 3 and '/' not in p[2]:
                x = p[2].lower()
                if STAMP_TOK.fullmatch(x) and re.search(r'_\d{1,2}$', x):
                    bare.add(x)
    toks |= stamp_tail_cands(bare)
    return sorted(toks - c.stamps)


def gen_batch(path):
    """The same candidates as `gen`, written as products for `namehash batch` (tools/namehash/product.go)."""
    E = Emit(path)
    gen(E)
    E.close()


# ---- seed rules (levels group) ------------------------------------------------------------------------------------
def gen_seeds2(c, E):
    """S3 space-planet packages, S4 stratagem videos."""
    # S3: packages/content/[hologram_]space_planet_<words of a planet setup name>[_NN]
    words = set()
    for n in c.names:
        if n.startswith(('packages/planets/', 'content/level_generation_settings/planet_settings/')):
            p = n.rsplit('/', 1)[1].split('_')
            for i in range(len(p)):
                for j in range(i + 1, len(p) + 1):
                    words.add('_'.join(p[i:j]))
    E.product([f'{pre}{w}' for w in sorted(words)
               for pre in ('packages/content/space_planet_', 'packages/content/hologram_space_planet_')],
              [''] + [f'_{i:02d}' for i in range(1, 6)])
    # S4: content/videos/stratagems/<Title_Case of a loadout/stratagem name>
    vids = set()
    for n in c.names:
        if n.startswith(('packages/generated/loadout/', 'content/videos/')):
            w = [x for x in n.rsplit('/', 1)[1].split('_') if x]
            if not w or len(w) > 6:
                continue
            for k in range(len(w)):
                for j in range(k + 1, len(w) + 1):
                    s = w[k:j]
                    vids.add('_'.join(x.capitalize() for x in s))
                    vids.add('_'.join(x.upper() if len(x) <= 3 else x.capitalize() for x in s))
    for v in sorted(vids):
        E.line(f'content/videos/stratagems/{v}')
        E.line(f'content/videos/ship_small/{v.lower()}')


# ---- G: location / satellite group names (ids are thin32 of a name) ------------------------------------------------
DATALIB = paths.DATALIB
DL_FILES = ['generated_location_groups', 'generated_satellite_groups', 'generated_stamp_settings',
            'generated_zone_data']
HASHPROBE = paths.HASHPROBE
GROUP_NAMES = os.path.join(CTX, 'group_names.tsv')   # id hex, name, kind, n stamps (written by `groups`)


def extract_datalib():
    """Decode the level-generation tables into context/other/dl/ (games/hd2/datalib_decode.py)."""
    from common import datalib_decode
    out = os.path.join(CTX, 'dl')
    os.makedirs(out, exist_ok=True)
    datalib_decode(DATALIB, out, DL_FILES, who='other.py', quiet=True)   # exits non-zero if the decode fails


def load_groups():
    """[(id int, kind, [level hashes])] from the decoded location and satellite groups."""
    import json
    out = []
    d = os.path.join(CTX, 'dl')
    fn = os.path.join(d, 'generated_location_groups.json')
    if os.path.exists(fn):
        for r in json.load(open(fn, encoding='utf-8')):
            v = r['value']
            if isinstance(v.get('id'), int):
                out.append((v['id'], 'location', []))
            for g in v.get('groups', []):
                if isinstance(g.get('id'), int):
                    out.append((g['id'], 'loc_group', [s['stamp_info']['path'][2:] for s in g['stamps']
                                                       if isinstance(s['stamp_info']['path'], str)]))
    fn = os.path.join(d, 'generated_satellite_groups.json')
    if os.path.exists(fn):
        for r in json.load(open(fn, encoding='utf-8')):
            v = r['value']
            if isinstance(v.get('id'), int):
                out.append((v['id'], 'sat_group', re.findall(r'"path": "0x([0-9a-f]{16})"', json.dumps(v))))
    return out


def groups_crack():
    """Crack group ids (thin32) with stamp-leaf and group-name grammars through hashprobe -thin; writes GROUP_NAMES.
    Thin hits on 1-stamp groups are leaf guesses: gen places them in every stamp dir, a 64-bit hit confirms them."""
    import subprocess
    c = Ctx()
    groups = load_groups()
    known = {}
    if os.path.exists(GROUP_NAMES):
        for line in open(GROUP_NAMES, encoding='utf-8'):
            p = line.rstrip('\n').split('\t')
            known[p[0]] = p[1]
    tgt = os.path.join(CTX, 'group_targets.tsv')
    with open(tgt, 'w') as f:
        for gid, kind, st in groups:
            if '%08x' % gid not in known:
                f.write('%s_%d\t32\t%08x\n' % (kind, len(st), gid))
    toks = vocab(c.names, 30000, 0)
    t2 = toks[:1500]
    heads = set()
    for b in ('missions', 'outpost', 'satellites', 'extraction_zone', 'exploration', 'objectives', 'cache'):
        heads.add(b)
        for fct in ('bugs', 'bug', 'cyborg', 'illuminate', 'squids', 'super_earth', 'se', 'generic', 'city',
                    'colony', 'enemy', 'cy', 'il', 'gen'):
            heads.add(b + '_' + fct)
    p = subprocess.Popen([HASHPROBE, tgt, '-thin'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def feed():
        W = p.stdin.write
        for h in sorted(heads):
            W(h + NL)
            W(''.join(f'{h}_{a}{NL}' for a in toks))
            for a in t2:
                W(''.join(f'{h}_{a}_{b}{NL}' for b in t2))
        for s in sorted(c.stems()):                       # stamp leaves (1-stamp groups are named after the stamp)
            W(''.join(f'{s}_{i:02d}{NL}' for i in range(1, 13)))
        p.stdin.close()
    import threading
    th = threading.Thread(target=feed)
    th.start()
    hits = p.stdout.read()
    th.join()
    p.wait()
    with open(GROUP_NAMES, 'a', encoding='utf-8') as f:
        for line in hits.splitlines():
            k, hx, name = line.split('\t')
            if hx not in known:
                known[hx] = name
                f.write(f'{hx}\t{name}\t{k}\n')
                print(hx, name, k)


def gen_groups(c, E):
    """G1: group names -> stamp names. 1-stamp groups: the leaf in every stamp dir + its package;
    satellites_<x> -> <pf>_sat_<x>[_<N>m]_NN; outpost_<f>_<d> -> <pf>_[city_|cave_]outpost_<d>_NN."""
    if not os.path.exists(GROUP_NAMES):
        return
    dirs = sorted(c.dirs)
    satd = sorted({d for d in dirs if d.endswith('/satellites')})
    pfs = {'bug': 'bug', 'bugs': 'bug', 'cyborg': 'cy', 'cy': 'cy', 'illuminate': 'il', 'il': 'il', 'se': 'se'}
    nums = ['_%02d' % i for i in range(0, 21)]
    sizes = [''] + ['_%dm' % i for i in (4, 8, 12, 16, 20, 24, 32)]
    leaves = []
    for line in open(GROUP_NAMES, encoding='utf-8'):
        hx, name = line.rstrip('\n').split('\t')[:2]
        if re.search(r'_\d\d$', name):
            leaves.append(name)
        elif name.startswith('satellites_'):
            x = name[len('satellites_'):]
            E.product([f'{d}/{pf}_sat_{x[len(pf) + 1:] if x.startswith(pf + "_") else x}' for pf in PF for d in satd],
                      sizes, nums)
        elif name.startswith('outpost_'):
            p = name.split('_')
            if len(p) == 3:
                pf = pfs.get(p[1], p[1])
                E.product([f'{d}/{pf}_{env}outpost_{p[2]}' for env in ('', 'city_', 'cave_', 'colony_') for d in dirs],
                          nums[1:13])
    E.product([d + '/' for d in dirs], leaves)
    E.lines(f'packages/generated/stamps/{name}' for name in leaves)


# ---- T: physics path tails (a physics stores the last 23 chars of its source path at +0x20) -------------------------
PHYSICS_TAILS = os.path.join(WORK, 'context', 'physics_tails.tsv')   # physics hash -> tail
TAIL_PREFIXES = ['bug', 'cy', 'il', 'se', 'gen', 'colony', 'city', 'nature', 'cave', 'world', 'hiveworld', 'squid',
                 'illuminate', 'cyborg', 'factory', 'military', 'industrial', 'tutorial', 'onboarding',
                 'city_se', 'cy_factory_city', 'cy_factory', 'gen_sub', 'gen_tac', 'gen_prime', 'bug_tac', 'cy_tac',
                 'il_tac', 'bug_prime', 'cy_prime', 'il_prime', 'cy_world', 'bug_cave', 'bug_hiveworld', 'gen_city',
                 'gen_colony', 'se_satellite', 'se_satellite_colony', 'bug_sat', 'cy_sat', 'il_sat', 'gen_sat']


def extract_physics_tails():
    """Dump every unresolved physics resource and write context/physics_tails.tsv (hash, 23-char tail)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from common import reslist, resdump, type_hash
    t_phys = type_hash('physics')
    targets = {l.split('\t')[2].strip() for l in open(TARGETS) if l.count('\t') >= 2}
    items = [(h, t) for h, t in reslist(['physics']) if h in targets]
    out = os.path.join(CTX, 'physics_dump')
    resdump(items, out)
    with open(PHYSICS_TAILS, 'w', encoding='utf-8') as f:
        for h, _ in items:
            fn = os.path.join(out, f'{h}.{t_phys}')
            if not os.path.exists(fn):
                continue
            b = open(fn, 'rb').read()[0x20:0x20 + 24].split(b'\0')[0]
            if b and all(32 < x < 127 for x in b):
                f.write(f'{h}\t{b.decode()}\n')


def tu_fragment(f):
    """The folder fragment in front of a tail's '/' can be (the end of) terrain_units or of its biome subfolders."""
    return any(x.endswith(f) for x in ('terrain_units', 'arctic', 'desert', 'forest'))


def tail_bodies(vocab_words, skip=frozenset(), tu_only=False):
    """Leaf bodies from the tails: complete the tail's first (cut) word with every vocabulary word ending in it.
    Tails with a '/' give the leaf exactly (tu_only: only when the folder fragment fits terrain_units/, so props
    like 'rops/cities_cy_crate_01' are not placed as terrain units)."""
    byend = collections.defaultdict(set)
    for w in vocab_words:
        for k in range(1, min(len(w), 12) + 1):
            byend[w[-k:]].add(w)
    bodies, exact = set(), set()
    if not os.path.exists(PHYSICS_TAILS):
        return bodies, exact
    for line in open(PHYSICS_TAILS, encoding='utf-8'):
        p = line.rstrip('\n').split('\t')
        if len(p) < 2:
            continue
        x = p[1]
        if p[0] in skip:
            continue
        if '/' in x:
            f, leaf = x.rsplit('/', 1)
            if not tu_only or tu_fragment(f.rsplit('/', 1)[-1]):
                exact.add(leaf)
        elif x.startswith('_'):
            bodies.add(x[1:])
        else:
            f, _, r = x.partition('_')
            for w in byend.get(f, set()) | {f}:
                bodies.add(w + ('_' + r if r else ''))
    return bodies, exact


def gen_tails(c, E):
    """T1: [<prefix>_]<completed tail> in every stamp dir and its terrain_units/ (the physics = terrain unit hash),
    plus packages/generated/stamps/<leaf>. T2: every known terrain unit -> its level, package, _mat0, _hmap.
    Found: world/city/city_se_<kind>_<WxD>m_destroyed_NN, world/city_factory/cy_factory_city_<kind>_*,
    planet_bug_hiveworld/stamps/world/caves/*, objectives/*_objective_locate_escape_pod_*, se_satellite_colony_*."""
    words = set()
    for n in c.names:
        for x in re.split(r'[/_]', n):
            if TOKEN.fullmatch(x) and not x.isdigit():
                words.add(x)
    known = set()                                         # resolved tails are skipped
    for fn in NAME_FILES:
        if os.path.exists(fn):
            for line in open(fn, encoding='utf-8', errors='replace'):
                p = line.split('	', 2)
                if len(p) > 2 and p[0] == 'murmur64':
                    known.add(p[1])
    bodies, exact = tail_bodies(words, known, tu_only=True)
    leaves = set(exact)
    for b in bodies:
        leaves.add(b)
        for p in TAIL_PREFIXES:
            leaves.add(p + '_' + b)
    dirs = sorted(c.dirs)
    leaves = sorted(leaves)
    E.product([f'{d}/terrain_units/' for d in dirs], leaves)   # the physics hash = terrain unit; T2 adds the level
    E.lines('packages/generated/stamps/' + lf for lf in leaves)
    tus = []
    for n in c.names:
        if '/terrain_units/' in n and '/stamps/' in n:
            d, leaf = n.split('/terrain_units/', 1)
            if '/' in leaf:
                continue
            E.line(f'{d}/{leaf}')
            E.line(f'{n}_mat0')
            E.line(f'{n}_hmap')
            tus.append(leaf)
    E.product([f'packages/generated/stamps/{leaf}' for leaf in tus], [''] + FACTIONS[1:4])
    # T3: biome variants of a level's terrain unit: <dir>/terrain_units/{arctic,desert,forest}/<leaf> (+_mat0)
    E.product([f'{d}/terrain_units/{b}/{leaf}' for d, leaf in (lv.rsplit('/', 1) for lv in sorted(c.levels))
               for b in ('arctic', 'desert', 'forest')], ['', '_mat0'])


# No W1 rule for weather_settings record ids: the ids are DL records, not resources, so they are never in targets.tsv
# and such a rule cannot hit in the loop (it would cost 307k lines a round).


def gen_stamp_proxies(c, E):
    """P1: city stamps have proxy levels + terrain units:
    <stamp dir>/proxy_<leaf> and <stamp dir>/terrain_units/proxy_<leaf> (proxy_city_se_commercial_54x54m_02,
    referenced by zone_data stamp groups / stamp proxies). 6 levels + 6 units found. Every known stamp level."""
    for n in sorted(c.levels):   # stamp levels only (not packages/generated/stamps/* or textures)
        if '/stamps/' in n and not n.rsplit('/', 1)[1].startswith('proxy_'):
            d, leaf = n.rsplit('/', 1)
            E.line(f'{d}/proxy_{leaf}')
            E.line(f'{d}/terrain_units/proxy_{leaf}')


def gen_unit_tails(c, E):
    """U1: any unit (not only terrain units) whose physics tail is unresolved. Leaf = the
    part after the tail's last '/', else every known bare name (n64/n32 values without '/') that ends with the
    23-char tail, else the tail itself. Placed in every known folder (not only stamp dirs). When the tail holds a
    folder fragment (e.g. 'rops/cities_cy_crate_01'), also <known dir>/<known dir component ending with the
    fragment>/<leaf>. Found this way plus the destruction_settings sort order (DestructionHashMap index = rank of
    the unit path, sorted case-insensitively with '_' after letters): content/env_super_earth/cities/
    {bot_assets/{cyborg_props,cyborg_corpses,cyborg_lights},bug_assets/rocks/neutral,props/{corpses,building_props,
    destroyed_cars,planters},buildings/<WxD>/{lower,upper}/00N/<WxD>_00N_slice_0N}, settlement/{streets,buildings},
    objectives/obj_common/printing_press (~150 names). ~10M lines."""
    if not os.path.exists(PHYSICS_TAILS):
        return
    known = set()
    bare = set()
    for fn in NAME_FILES:
        if os.path.exists(fn):
            for line in open(fn, encoding='utf-8', errors='replace'):
                p = line.rstrip('\n').split('\t')
                if len(p) > 2:
                    if p[0] == 'murmur64':
                        known.add(p[1])
                    if '/' not in p[2] and ' ' not in p[2] and len(p[2]) >= 23:
                        bare.add(p[2].lower())
    bysuf = collections.defaultdict(set)
    for b in bare:
        bysuf[b[-23:]].add(b)
    dirs = set()
    comps = set()
    for n in c.names:
        if '/' in n and ' ' not in n:
            d = n.rsplit('/', 1)[0]
            while d and d not in dirs:
                dirs.add(d)
                comps.add(d.rsplit('/', 1)[-1])
                d = d.rsplit('/', 1)[0] if '/' in d else ''
    dirs = sorted(dirs)
    leaves = set()
    frag = collections.defaultdict(set)
    for line in open(PHYSICS_TAILS, encoding='utf-8'):
        h, _, t = line.rstrip('\n').partition('\t')
        if h in known or not t:
            continue
        if '/' in t:
            f, leaf = t.rsplit('/', 1)
            leaves.add(leaf)
            f = f.rsplit('/', 1)[-1]
            if f:
                frag[f].add(leaf)
        else:
            leaves.add(t)
            leaves.update(bysuf.get(t, ()))
    dsl = [d + '/' for d in dirs]
    E.product(dsl, sorted(leaves))
    for f, lvs in sorted(frag.items()):
        # the 200 closest completions (shortest first, then by name: the same 200 every run)
        fc = sorted((x for x in comps if x.endswith(f)), key=lambda x: (len(x), x))[:200]
        E.product(dsl, [x + '/' for x in fc], sorted(lvs))
    # U1b (the cut first word completed as in T1) is the big job `unit_cut` (~1e8: every known folder x bodies)


def unit_cut_parts(c):
    """U1b: unit physics whose tail starts with a cut word ('pawner_shrieker_bulb_01' ->
    city_bug_spawner_shrieker_bulb_01): complete the first word as T1 does (tail_bodies) and place the body in every
    known folder. Holdout on the 209 named units of that kind (outside terrain_units): 68 rebuilt (leaf = one
    completed word and folder known from other names); placing them only in stamp folders rebuilt none.
    -> (folders with '/', bodies)."""
    known = set()
    for fn in NAME_FILES:
        if os.path.exists(fn):
            for line in open(fn, encoding='utf-8', errors='replace'):
                p = line.split('\t', 2)
                if len(p) > 2 and p[0] == 'murmur64':
                    known.add(p[1])
    words, dirs = set(), set()
    for n in c.names:
        for x in re.split(r'[/_]', n):
            if TOKEN.fullmatch(x) and not x.isdigit():
                words.add(x)
        if '/' in n and ' ' not in n:
            d = n.rsplit('/', 1)[0]
            while d and d not in dirs:
                dirs.add(d)
                d = d.rsplit('/', 1)[0] if '/' in d else ''
    bodies, _ = tail_bodies(words, known)
    return [d + '/' for d in sorted(dirs)], sorted(bodies)


def extract():
    """Stamp-like tokens from the string dumps: tokens ending in _N/_NN, all tail-suffixes, prefixed variants."""
    os.makedirs(CTX, exist_ok=True)
    try:
        extract_physics_tails()
    except Exception as e:
        print('physics tail dump failed:', e, file=sys.stderr)
    try:
        extract_datalib()
    except Exception as e:  # the stamp tokens below do not depend on it
        print('datalib decode failed:', e, file=sys.stderr)
    tok = STAMP_TOK
    raw = set()
    for fn in STRING_FILES:
        if not os.path.exists(fn):
            continue
        for line in open(fn, encoding='utf-8', errors='ignore'):
            if '_' not in line:
                continue
            for m in tok.findall(line):
                if re.search(r'_\d{1,2}$', m):
                    raw.add(m)
    cand = stamp_tail_cands(raw)
    with open(os.path.join(CTX, 'stamp_tokens.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(sorted(cand)) + '\n')
    # zone / city words for the city big search
    zw = set()
    for fn in STRING_FILES:
        if not os.path.exists(fn):
            continue
        for line in open(fn, encoding='utf-8', errors='ignore'):
            if 'city' not in line:
                continue
            for m in tok.findall(line):
                if 'city' in m:
                    zw.update(x for x in m.split('_') if x.isalpha())
    with open(os.path.join(CTX, 'city_words.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(sorted(zw)) + '\n')
    print(len(raw), 'stamp-like tokens,', len(cand), 'candidates;', len(zw), 'city words', file=sys.stderr)


def write_part(name, lines):
    path = os.path.join(BIG, name)
    lines = list(dict.fromkeys(lines))
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join('<empty>' if x == '' else x for x in lines) + '\n')
    return path, len(lines)


def big():
    """Part files for the namehash product searches; prints the commands and candidate counts."""
    os.makedirs(BIG, exist_ok=True)
    c = Ctx()
    cmds = []

    def cmd(tag, parts):
        tot = 1
        for _, n in parts:
            tot *= n
        out = os.path.join(BIG, f'hits_{tag}.tsv')
        cmds.append((tag, tot, f'"{NAMEHASH}" product "{TARGETS}" "{out}" 8 ' + ' '.join(f'"{p}"' for p, _ in parts)))

    # (1) city levels: content/env_shared/stamps/world/city/city_[se_]<kind>_<W>x<D>[m]_NN
    cw = set()
    cwf = os.path.join(CTX, 'city_words.txt')
    if os.path.exists(cwf):
        real = set(vocab(c.names, 20000, 0))  # the string words are noisy (truncated): keep real name words
        cw = {l.strip() for l in open(cwf, encoding='utf-8') if l.strip()} & real
    for n in c.names:
        if '/stamps/world/city/' in n:
            cw.update(x for x in n.rsplit('/', 1)[1].split('_') if x.isalpha())
    cw |= set('commercial residential shopping parkland downtown factory industrial military government road roads '
              'park generic filler end underpass broken wall plaza square street streets alley bridge tunnel '
              'highway intersection corner block blocks building buildings tower towers market harbor port station '
              'rail railway metro parking lot lots construction ruins ruin destroyed illuminate cyborg bug bugs '
              'crater rubble barricade checkpoint monument statue fountain garden gardens civic office offices '
              'apartment apartments housing slum slums warehouse warehouses dock docks canal plant power '
              'hospital school church cathedral stadium arena mall skyscraper habs colony se'.split())
    cw = sorted(w for w in cw if 1 < len(w) < 16)
    top = vocab(c.names, 1500, 0)
    kinds = set(top) | set(cw)
    for a in cw:
        for b in cw:
            if a != b:
                kinds.add(a + '_' + b)
    for a in cw:
        for b in ('destroyed', 'illuminate', 'cyborg', 'bug', 'military', 'industrial', 'government'):
            kinds.add(a + '_' + b)
    pre = 'content/env_shared/stamps/world/city/city_'
    k1 = [pre + se + k + '_' for se in ('', 'se_') for k in sorted(kinds)]
    dims = [str(i) for i in range(1, 65)] + ['%02d' % i for i in range(1, 10)]
    p1 = write_part('city_kind.txt', k1)
    p2 = write_part('city_w.txt', dims)
    p3 = write_part('city_xd.txt', ['x' + d for d in dims])
    p4 = write_part('city_m_nn.txt', [m + '_%02d' % i for m in ('m', '') for i in range(1, 21)])
    cmd('city', [p1, p2, p3, p4])
    p5 = write_part('city_single.txt', [s + '_%02d' % i for s in [''] + ['m'] for i in range(1, 21)])
    cmd('city_single', [p1, p2, p5])

    # (2) biome world stamps: content/<planet>/stamps/<g>/<forms(w)>/<biome>_<w>[_<size>]_NN
    words = vocab(c.names, 30000, 30000)
    lines = []
    for t in c.tops:
        if not t.startswith('planet_'):
            continue
        bio = set(t.split('_')[1:]) - {'forest', 'desert', 'arctic', 'bug', 'homeworld'} or {t.split('_')[-1]}
        for w in words:
            parts = w.split('_')
            cats = forms(parts[0]) | forms(parts[-1])
            for k in sorted(cats):
                for g in ('world', 'locations'):
                    for b in sorted(bio):
                        lines.append(f'content/{t}/stamps/{g}/{k}/{b}_{w}')
    b1 = write_part('biome_base.txt', lines)
    b2 = write_part('biome_size.txt', [''] + ['_%dm' % i for i in (2, 4, 6, 8, 10, 12, 16, 20, 24, 32, 48, 64)]
                    + ['_small', '_medium', '_large', '_big'])
    b3 = write_part('biome_nn.txt', ['_%02d' % i for i in range(1, 21)] + [''])
    cmd('biome', [b1, b2, b3])

    # (3) mission stamps: locations/objectives/<pf>_<type><verb>_<noun>[_city|_colony][_NN]
    verbs = set('destroy kill steal hack raise retrieve collect extract evacuate launch upload defend activate clear '
                'eliminate assassinate sabotage neutralize prevent shoot document gather blow raze hijack escort '
                'disable rescue recover secure capture purge burn find repair restore fire deliver pickup dropoff '
                'protect escort transport claim unlock reclaim interrupt poison board shutdown cleanse spread plant '
                'detonate track scan deploy reactivate liberate investigate locate mine drill harvest'.split())
    for n in c.names:
        leaf = n.rsplit('/', 1)[-1]
        if n.startswith('packages/content/') or '/locations/objectives/' in n:
            p = [x for x in leaf.split('_') if not x.isdigit()]
            for x in p[1:3]:
                if x not in ('prime', 'sub', 'tac', 'city', 'colony', 'cave') and x.isalpha():
                    verbs.add(x)
    types = ['', 'prime_', 'sub_', 'tac_', 'city_', 'colony_', 'cave_', 'world_', 'city_prime_', 'city_tac_',
             'colony_tac_', 'city_sub_', 'colony_sub_', 'colony_prime_']
    obj = 'content/env_shared/stamps/locations/objectives/'
    m1 = write_part('obj_head.txt', [f'{obj}{p}_{t}{v}_' for p in PF for t in types for v in sorted(verbs)])
    m2 = write_part('obj_noun.txt', vocab(c.names, 20000, 20000))
    m3 = write_part('obj_tail.txt', [c2 + n for c2 in ('', '_city', '_colony') for n in
                                     [''] + ['_%02d' % i for i in range(1, 13)]])
    cmd('obj', [m1, m2, m3])

    # (6) R6 strings-tail placement: live stamp tokens in every stamp dir and in
    #     <root>/stamps/<group>/<forms of the token's words>/
    toks = stamp_tokens(c)
    dirs = sorted(c.dirs)
    r1 = write_part('strtail_dirs.txt', [d + '/' for d in dirs])
    r2 = write_part('strtail_toks.txt', toks)
    cmd('strtail', [r1, r2])
    roots = sorted({'/'.join(d.split('/')[:3]) for d in dirs})
    r3 = write_part('strtail_roots.txt', [f'{r}/stamps/{g}/' for r in roots for g in GROUPS])
    r4 = write_part('strtail_cats.txt', [f'{k}/{t}' for t in toks for k in sorted(stamp_cats(t))])
    cmd('strtail_cats', [r3, r4])

    # (7) cyborg-factory biome stamps in a folder no rule knows (see big_cyborg_factory)
    big_cyborg_factory(c, write_part, cmd)

    # (8) U1b: cut-first-word unit tails in every known folder
    ud, ub = unit_cut_parts(c)
    if ub:
        cmd('unit_cut', [write_part('unit_cut_dirs.txt', ud), write_part('unit_cut_bodies.txt', ub)])

    for tag, tot, line in cmds:
        print(f'# {tag}: {tot / 1e9:.1f}G candidates')
        print(line)


WORDS_ALPHA = os.path.join(WORK, 'wordlists', 'words_alpha.txt')
FACTORY_TAIL = re.compile(r'^(.*?)factory_((?:[a-z]+_)?\d+m_\d+)$')


def factory_leaves(c, known_hashes=None):
    """Leaves of the cyborg-factory biome stamps from the unresolved physics tails 'c_cyborg_factory_16m_01',
    '_factory_generic_64m_01', 'g_factory_geyser_16m_01': the cut front is completed with the biome words of the
    cyborg-factory regions (region_<biome>_cyborg_factory + the words of their planet folders), so 'c_cyborg_' ->
    'arctic_cyborg_', 't_cyborg_' -> 'desert_cyborg_', 'g_' -> 'cyborg_' / '<biome>_cyborg_', '_' -> any head."""
    if not os.path.exists(PHYSICS_TAILS):
        return []
    if known_hashes is None:
        known_hashes = set()
        for fn in NAME_FILES:
            if os.path.exists(fn):
                for line in open(fn, encoding='utf-8', errors='replace'):
                    p = line.split('\t', 2)
                    if len(p) > 2 and p[0] == 'murmur64':
                        known_hashes.add(p[1])
    regions = set()
    for n in c.names:
        m = re.search(r'(?:^|/)region_([a-z]+)_cyborg_factory$', n)
        if m:
            regions.add(m.group(1))
    bio = set(regions)
    for t in c.tops:
        if t.startswith('planet_') and t.split('_')[-1] in regions:
            bio.update(t.split('_')[1:])
    heads = ['cyborg_'] + [f'{b}_cyborg_' for b in sorted(bio)] + [f'{b}_' for b in sorted(bio)]
    leaves = set()
    for line in open(PHYSICS_TAILS, encoding='utf-8'):
        h, _, t = line.rstrip('\n').partition('\t')
        m = FACTORY_TAIL.match(t)
        if h in known_hashes or not m or '/' in t:
            continue
        pre, rest = m.groups()
        for hd in heads:
            if hd.endswith(pre):
                leaves.add(f'{hd}factory_{rest}')
    return sorted(leaves)


def big_cyborg_factory(c, write_part, cmd):
    """(7) Cyborg-factory biome stamps: ~45 unnamed levels + terrain units in the region
    archives of the cyborg-factory planets (generated_zone_data zones 35, 49, 63, 69, 80); their physics tails give
    the leaves (factory_leaves), the folder is new: content/<planet_*|env_shared*|env_cyborg>/stamps/[world/|
    locations/]<new folder>/ with the terrain unit (+ _hmap, _mat0) in terrain_units/ and the level next to it.
    Job cyfac_word: one folder word (words_alpha + the index vocabulary); cyfac_2tok: two index tokens a_b."""
    leaves = factory_leaves(c)
    if not leaves:
        return
    roots = [t for t in c.tops if t.startswith(('planet_', 'env_shared')) or t == 'env_cyborg']
    heads = [f'content/{t}/stamps/{g}' for t in roots for g in ('', 'world/', 'locations/')]
    forms = [f'/terrain_units/{lf}{s}' for lf in leaves for s in ('', '_hmap', '_mat0')] + [f'/{lf}' for lf in leaves]
    toks = vocab(c.names, 30000, 0)
    words = set(t for t in toks if t.isalpha())
    if os.path.exists(WORDS_ALPHA):
        words |= {w for w in (line.strip().lower() for line in open(WORDS_ALPHA, encoding='utf-8', errors='ignore'))
                  if re.fullmatch(r'[a-z]{2,24}', w)}
    f1 = write_part('cyfac_heads.txt', heads)
    f2 = write_part('cyfac_word.txt', sorted(words))
    f3 = write_part('cyfac_forms.txt', forms)
    cmd('cyfac_word', [f1, f2, f3])
    t2 = [t for t in toks if TOKEN.fullmatch(t)][:3000]
    f4 = write_part('cyfac_tok_a.txt', [t + '_' for t in t2])
    f5 = write_part('cyfac_tok_b.txt', t2)
    cmd('cyfac_2tok', [f1, f4, f5, f3])


# ---- structure rules (packages/entities/levels) ------------------------------------------------------------------
VO_LANGS = ['us', 'gb', 'bp', 'de', 'es', 'fr', 'it', 'jp', 'ms', 'cn', 'ko', 'pl', 'ru', 'tc', 'pt']
VO_PACKS = ['soldier_male1', 'soldier_female1', 'soldier_female2', 'purist', 'hotshot', 'cowboy', 'optimist',
            'vipercommando', 'ship', 'base_faction', 'seaf_faction', 'mission_tutorial', 'tutorial', 'radio',
            'mission_civilian', 'civilian', 'city_civilian', 'cutscene']


def gen_structure(c, E):
    """V1 VO packages, V2 planet shading-environment entities, V3 vista levels/units, V4 override level pairs."""
    names = c.names
    # V1
    leaves = set(VO_PACKS) | {n.split('/')[-1] for n in names if n.startswith('packages/content/')}
    E.product([f'packages/generated/localization/{lang}/' for lang in VO_LANGS],
              ['cutscene_localization'] + [f'{x}_vo' for x in sorted(leaves)])
    # V2: bases from planet packages (packages/planets/planet_<biome>_<planet>_<variant>) and known shading envs
    bases = set()
    for n in names:
        if n.startswith('packages/planets/planet_'):
            bases.add(n.split('/')[-1])
        m = re.match(r'content/[^/]+/assets/shading_environments/(?:shading_env_|color_grading/|asset_grading/)(.*)$', n)
        if m:
            bases.add(re.sub(r'_(day|night|sunset|asset_grading)$', '', m.group(1)))
    xb = {'rocky', 'savanna', 'desert', 'forest', 'arctic', 'swamp', 'superearth', 'snowy_forest', 'magma', 'oasis'}
    for b in bases:
        p = b.split('_')
        for i in range(len(p)):
            for j in range(i + 1, len(p) + 1):
                xb.add('_'.join(p[i:j]))
    roots = sorted({'/'.join(n.split('/')[:2]) for n in names if n.startswith(('content/planet_', 'content/env_shared'))})
    kinds = ['shading_env_{}', 'color_grading/{}_day', 'color_grading/{}_night', 'color_grading/{}_sunset',
             'asset_grading/{}_asset_grading', 'grading_{}_day', 'grading_{}_night', 'grading_{}_sunset',
             'water/{}_water', '{}_water', 'water_{}']
    E.product([f'{r}/assets/shading_environments/' for r in roots], [k.format(b) for b in sorted(xb) for k in kinds])
    # V3 vista levels + vista units
    vw = ['', 'mountain', 'mountains', 'island', 'cities', 'city', 'lowlands', 'highlands', 'glacier', 'dunes',
          'prime', 'active', 'tutorial', 'lakes', 'cliffs', 'canyon', 'forest', 'volcano', 'hive', 'caves']
    vb = sorted(xb | {'gp_hiveworld', 'superearth', 'savanna', 'rocky', 'forest', 'desert', 'arctic'})
    vn = ['', '_01', '_02', '_03']
    E.product([f'content/levels/vistas/{b}_vista' + (f'_{w}' if w else '') for b in vb for w in vw], vn)
    gen_vista_units(c, E, vw)
    # V4 planet-override level pairs (needs context/other/dl/generated_planet_override_settings.json if extracted;
    # otherwise reads the decoded data library of the snapshot)
    import glob, gzip, json
    f = glob.glob(os.path.join(paths.SNAPSHOT, 'datalib-decoded',
                               'generated_planet_override_settings.*.json.gz'))
    if not f:
        return
    from common import murmur64  # noqa
    known = {'%016x' % murmur64(n): n for n in names if n.startswith('content/planet_')}
    for e in json.load(gzip.open(f[0], 'rt', encoding='utf-8')):
        for o in e['value']['overrides']:
            vs = set(o['name'].split('_')[1:])
            for r in o['resources']:
                if r['type'] != 'level':
                    continue
                a = r['replace'] if not r['replace'].startswith('0x') else known.get(r['replace'][2:])
                b = r['replace_with'] if not r['replace_with'].startswith('0x') else known.get(r['replace_with'][2:])
                if a and not b:
                    m = re.match(r'(content/[^/]+/stamps(?:/world)?)/(?:([^/]+)/)?([^/]+)$', a)
                    if not m:
                        continue
                    root, cat, leaf = m.groups()
                    p = leaf.split('_')
                    for v in vs:
                        for vd in (f'variation_{v}', f'variation_{v}/{cat}' if cat else f'variation_{v}'):
                            for i in range(1, len(p) + 1):
                                l2 = '_'.join(p[:i] + [v] + p[i:])
                                E.line(f'{root}/{vd}/{l2}')
                                E.line(f'{root}/{vd}/terrain_units/{l2}')
                elif b and not a:
                    m = re.match(r'(content/[^/]+/stamps(?:/world)?)/(.*)/([^/]+)$', b)
                    if not m:
                        continue
                    root, vd, leaf = m.groups()
                    v = vd.split('/')[0].replace('variation_', '')
                    base = leaf.replace('_' + v, '')
                    cats = {x.split('/')[-1] for x in c.dirs if x.startswith(root + '/')} | set(base.split('_'))
                    for k in cats:
                        for k2 in (k, k + '_blocker', 'blocker_' + k):
                            E.line(f'{root}/{k2}/{base}')
                            E.line(f'{root}/{k2}/terrain_units/{base}')




def gen_vista_units(c, E, vw):
    """V3 vista units (~65 unnamed units/materials in the content/levels/vistas/* archives).
    Known shapes: planet_desert_oasis/assets/vistas/oasis_vista_6km_01 (+ materials/m_oasis_vista_6km_01),
    planet_forest_primordial/assets/vistas/vista_primordial_island_01 (reversed order; m_vista_primordial_20km_01),
    env_shared_arctic/assets/vistas/arctic_vista_generic_01/arctic_vista_generic_01 (<leaf>/<leaf>, materials/ inside),
    planet_desert_rocky/assets/vistas/rocky_vista_rock/rocky_vista_rock_01 (folder = leaf without its number, or its
    plural: sandy_vista_rocks/sandy_vista_rock_01), primordial/assets/vistas/neutral_vista_volcano_01/... .
    Roots content/planet_* and content/env_shared_*; biome = the root's words + 'neutral'; word = vista words of known
    names (+ the level words) or a distance <N>km (N 1-50); both orders <b>_vista_<w> / vista_<b>_<w>; '', _01.._03."""
    words = set(vw)
    for n in c.names:
        if '/vistas/' in n:
            words |= {t for t in n.rsplit('/', 1)[1].split('_') if t.isalpha() and t not in ('m', 'vista')}
    words = sorted(words | {f'{i}km' for i in range(1, 51)})
    nn = ['', '_01', '_02', '_03']
    for t in c.tops:
        if not t.startswith(('planet_', 'env_shared_')):
            continue
        tw = [x for x in t.split('_') if x not in ('planet', 'env', 'shared')]
        bs = sorted(set(tw) | {'_'.join(tw), 'neutral'})
        bodies = sorted({f'{b}_vista' + (f'_{w}' if w else '') for b in bs for w in words}
                        | {f'vista_{b}' + (f'_{w}' if w else '') for b in bs for w in words})
        leaves = [x + k for x in bodies for k in nn]
        d = f'content/{t}/assets/vistas/'
        E.product(d, ['', 'materials/m_', 'materials/'], leaves)
        E.product(d, [f'{lf}/{lf}' for lf in leaves] + [f'{lf}/materials/m_{lf}' for lf in leaves])
        E.product(d, [f'{x}{s}/{m}{x}' for x in bodies for s in ('', 's') for m in ('', 'materials/m_')], nn)


def gen_biome_terrain_units(c, E):
    """B1: per-biome terrain units of every known stamp level:
    <dir>/terrain_units/{arctic,desert,forest}/<leaf>[_mat0], <dir>/terrain_units/<leaf>_hmap."""
    for lv in sorted(c.levels):
        d, leaf = lv.rsplit('/', 1)
        E.line(f'{d}/terrain_units/{leaf}_hmap')
        E.line(f'{d}/terrain_units/{leaf}_mat0')
        for b in ('arctic', 'desert', 'forest'):
            E.line(f'{d}/terrain_units/{b}/{leaf}')
            E.line(f'{d}/terrain_units/{b}/{leaf}_mat0')


# B2 families: stamp families found from physics tails, with sibling numbers/sizes.
B2_SIZES = ['%dx%dm' % (a, b) for a in (8, 16, 32, 54, 64, 96) for b in (8, 16, 32, 54, 64, 96)] +            ['%dm' % a for a in (4, 8, 16, 24, 32, 48, 64, 96)]
B2_FAMILIES = [
    ('content/env_shared/stamps/world/colony_bug/wall', ['se_colony_wall_bug_{s}_{n}', 'se_colony_wall_corner_outer_bug_{s}_{n}',
                                                         'se_colony_wall_corner_inner_bug_{s}_{n}', 'se_colony_wall_gate_bug_{s}_{n}']),
    ('content/env_shared/stamps/world/colony_cyborg/wall', ['se_colony_cyborg_wall_{s}_{n}', 'se_colony_cyborg_wall_gate_{s}_{n}',
                                                            'se_colony_cyborg_wall_corner_outer_{s}_{n}',
                                                            'se_colony_cyborg_wall_corner_inner_{s}_{n}']),
    ('content/env_shared/stamps/world/colony/wall', ['se_colony_wall_corner_outer_{s}_{n}', 'se_colony_wall_corner_inner_{s}_{n}']),
    ('content/env_shared/stamps/world/colony_cyborg/residential', ['se_colony_cyborg_residential_{s}_{n}']),
    ('content/env_shared/stamps/world/city', ['city_se_downtown_{s}_plaza_{n}', 'city_se_downtown_{s}_plaza_destroyed_{n}',
                                              'city_se_downtown_{s}_destroyed_plaza_{n}']),
    ('content/env_shared/stamps/world/city_illuminate', ['city_se_downtown_{s}_plaza_{n}_illuminate']),
    ('content/env_shared/stamps/world/city_illuminate/roads', ['city_se_road_{s}_{n}_illuminate']),
    ('content/env_shared/stamps/locations/objectives', ['il_desecrate_water_temples_{n}',
                                                        'il_prevent_invasion_foothold_landing_area_{z}_{n}',
                                                        'cy_factory_city_obj_destroy_cooling_structure_{n}']),
    ('content/env_shared_desert/stamps/world/generic', ['bones_creature_{k}_{n}']),
    ('content/planet_forest_moor/stamps/locations/exploration', ['moor_mountain_exploration_crashed_ship_{n}']),
    ('content/env_shared/stamps/locations/objectives', ['gen_objective_destroy_rogue_research_station_{n}',
                                                        'bug_objective_oil_rig_drilling_hive_world_{n}',
                                                        'bug_sub_retrieve_se_equipment_hive_world_{n}']),
    ('content/env_shared/stamps/locations/outposts/bug', ['bug_outpost_predator_{z}_stalkerlair_satellite_{n}']),
    ('content/env_shared/stamps/world/colony/markings', ['se_colony_roadmarking_{k}_{n}', 'se_colony_roadmarking_crossing_{k}_{n}']),
    ('content/env_bugs/stamps/bug/hive', ['bug_infested_colony_{s}_{n}', 'bug_infested_colony_route_{s}_{n}', 'bug_geyser_{s}_{n}']),
    ('content/env_bugs/stamps/bug/hiveworld', ['bug_hiveworld_delta_{s}_{n}']),
    ('content/env_bugs/stamps/bug/bug_wastes', ['bug_wastes_{s}_{n}', 'bug_wastes_route_{s}_{n}']),
    ('content/planet_arctic_glacier/stamps/world/mountains_blocker', ['arctic_mountains_blocker_{s}_{n}']),
    ('content/env_shared/stamps/locations/tests', ['il_modularkit_playtest']),
    ('content/env_shared/stamps/locations/objectives/horde_mode', ['se_objective_horde_colony_{n}']),
]


def gen_stamps2_families(c, E):
    """B2: leaves solved from terrain-unit physics tails with gpusolve -ends (tail =
    the known ending, 1-8 bytes solved in front) and gpuprod dirs x heads x (word completion + tail):
    colony_bug/wall/se_colony_wall_bug_*, colony_cyborg/{wall,residential}/se_colony_cyborg_*, colony/wall corners,
    city/city_se_downtown_54x54m_plaza_*, city_illuminate/roads/city_se_road_8x8m_NN_illuminate,
    objectives/il_desecrate_water_temples_NN, il_prevent_invasion_foothold_landing_area_<size>_NN,
    cy_factory_city_obj_destroy_cooling_structure_NN, env_shared_desert/stamps/world/generic/bones_creature_32_NN
    (terrain units in terrain_units/desert/), planet_forest_moor/stamps/locations/exploration/
    moor_mountain_exploration_crashed_ship_01; content/levels/{cutscene_departure,cutscene_extraction,
    hellpod_launch}_bot_war. Each with terrain unit, _hmap, _mat0, package [/illuminate|/cyborg|/bugs].
    Also: objectives/gen_objective_destroy_rogue_research_station_NN, bug_objective_oil_rig_drilling_hive_world_NN,
    bug_sub_retrieve_se_equipment_hive_world_NN (3-4 token heads: gpusolve beginning = dir x 2-token prefix x token
    x 2 brute chars, tail = ending); outposts/bug/bug_outpost_predator_medium_stalkerlair_satellite_01;
    world/colony/markings/se_colony_roadmarking_{n,e,crossing_N}_NN; a new layer content/env_bugs/stamps/bug/
    {hive,hiveworld,bug_wastes}/ (bug_infested_colony_*, bug_geyser_16m_01, bug_hiveworld_delta_*, bug_wastes_*;
    found by gpusolve solving the last dir word in front of '/<leaf>'); planet_arctic_glacier/stamps/world/
    mountains_blocker/arctic_mountains_blocker_*; locations/tests/il_modularkit_playtest. Packages with a
    known leaf but no level found yet: cy_factory_city_outpost_{easy_01..04,hard_01,medium_01,02}/cyborg,
    se_objective_horde_colony_{01,05..08} (the latter are in locations/objectives/horde_mode/, found by gpusolve
    dir-solve: beginning = content/<root>/<mid>/ x word prefix x 2 brute chars, ending = '/<leaf>'; location group
    0x3823ed6d = thin32 'horde', satellite group 0xd95ce3d6 = 'satellites_bug_shriekernest')
    Every location/satellite group has a package packages/generated/location_groups/<group name>
    (18 found, e.g. missions_bugs_hive, extraction_zone_*, horde, crossing, delivery, satellites_bug_shriekernest),
    so a 64-bit package hit confirms a thin32 group name."""
    nums = ['%02d' % i for i in range(1, 13)]
    for d, pats in B2_FAMILIES:
        leaves = []
        for p in pats:
            for n in nums:
                for s in (B2_SIZES if '{s}' in p else ['']):
                    for z in (('small', 'medium', 'large', 'easy', 'hard') if '{z}' in p else ('',)):
                        for k in (('8', '16', '20', '24', '32', '48', '64', '1', '2', '3', '4', '5', 'n', 'e', 's', 'w')
                                  if '{k}' in p else ('',)):
                            leaves.append(p.format(s=s, n=n, z=z, k=k))
        E.lines(f'{d}/{leaf}' for leaf in leaves)
        E.product([f'{d}/terrain_units/{leaf}' for leaf in leaves], ['', '_hmap', '_mat0'])
        E.product([f'packages/generated/stamps/{leaf}' for leaf in leaves], ['', '/illuminate', '/cyborg', '/bugs'])
    # location-group packages: packages/generated/location_groups/<group name> for every group name
    gfile = os.path.join(CTX, 'group_names.tsv')
    if os.path.exists(gfile):
        for line in open(gfile, encoding='utf-8'):
            p = line.rstrip('\r\n').split('\t')
            if len(p) >= 2 and p[1]:
                E.line(f'packages/generated/location_groups/{p[1]}')
    E.product([f'content/levels/{w}' for w in ('cutscene_departure', 'cutscene_extraction', 'cutscene_arrival',
                                               'cutscene_intro', 'hellpod_launch', 'hellpod_landing', 'arrival_travel',
                                               'departure_travel', 'main_menu', 'cutscene_launch')],
              ['', '_bot_war', '_illuminate_war', '_bug_war'])


PLACEMENT_DIRS = ('content/fac_helldivers/equipment/permanent_gear', 'content/markers/tutorial_markers',
                  'content/env_cyborg/factory_cities/rocks', 'content/fac_cyborgs/projectiles',
                  'content/env_shared/assets/terrain_projectors/generated',
                  'content/env_super_earth/military_base/chainlink_fence', 'content/env_bugs/assets/speedtrees/bug_foliage',
                  'content/env_cyborg/cyborg_oil_pipelines', 'content/markers/vehicle_markers',
                  'content/env_super_earth/tutorial/floor_assets', 'content/fac_helldivers/equipment/permanent_gear/knife',
                  'content/env_space/planets', 'content/env_space/planets/materials', 'content/effects/meshes/glass_pieces')


def gen_placement(c, E):
    """L1: units whose leaf is known (thin32 scene/mesh node) but not their folder.
    Found with gpusolve -ends '/leaf','/leaf/leaf' over <known dir><english word><1-8 solved bytes> and physics tails:
    permanent_gear/<leaf>/<leaf> (intel_pda, sample_pouch, adrenaline_shot, stratagem_pad, target_designator),
    markers/tutorial_markers/<weapon> (assault_rifle, standard_pistol), factory_cities/rocks/factory_road_embankment_
    rock_NN, fac_cyborgs/projectiles/<leaf>/<leaf>. Rule: every known thin32 name (as leaf and leaf/leaf) in these dirs.
    L2: a package that references only 1-4 unknown units often names one of them: packages/content/minimap_<x>_projector
    -> content/env_shared/assets/terrain_projectors/generated/minimap_<x>_projector (36 units). Rule: every package
    leaf in these dirs too.
    L3: the folder is often a compound of a leaf token: military_base/chainlink_fence/se_chainfence_* (10 names, incl.
    _wall_half_broken, _wall_barbedwire_full_tutorial, m_chainfence); speedtrees/bug_foliage/bug_gloom_growth_*;
    env_cyborg/cyborg_oil_pipelines/cyborg_pipeline_* (7 units); markers/vehicle_markers/{colony_rover,frv}.
    L4: <token>_<word>/ folders (gpuprod per 5 targets: dirs x '<leaf token>_' x English word/ x leaf):
    env_super_earth/tutorial/floor_assets/tutorial_* (all 25 tutorial room walls/floors/ceilings); known dir + English
    word + common folder word: permanent_gear/knife/knife_standard/knife_standard.
    L5: space-planet unit materials (slots surface/glow) live in content/env_space/planets/materials/:
    hologram[_<arctic|desert|forest>]_glow, {mission,unique}_planet_<biome>[_<variant>][_hologram] (biome = the planet
    folder words: desert_acid, forest_moor_tundra, forest_primordial_purple, oasis_bleak, ...), textures/ocean_lookup,
    textures/common/cloud_mask_data_2 (shared planet textures sit in textures/common/).
    The planet units themselves are still unplaced. <token>_<suffix>/ folders: effects/meshes/glass_pieces/."""
    leaves = set()
    for n in c.names if c is not None else ():
        if n.startswith('packages/'):
            leaves.add(n.rsplit('/', 1)[1])
    for f in NAME_FILES:
        if not os.path.exists(f):
            continue
        for line in open(f, encoding='utf-8', errors='replace'):
            q = line.rstrip('\n').split('\t')
            if len(q) >= 3 and q[0] == 'thin32' and re.fullmatch(r'[a-z0-9_]{4,60}', q[2].lower()):
                leaves.add(q[2].lower())
    leaves = sorted(leaves)
    dsl = [d + '/' for d in PLACEMENT_DIRS]
    E.product(dsl, leaves)
    for ch in chunks(leaves, 200_000):
        E.product(dsl, [f'{x}/{x}' for x in ch])


def gen_packages2(c, E):
    """P1-P6. Source: boot resource 0x7056bc19c69f0f07.hash_lookup = key -> package maps. Each key is the source
    resource; the package name follows from it:
    P1 map5 entity delta (add_path, generated_entity_deltas) -> packages/generated/deltas/<leaf of the delta path>:
       weapon attachments (<attachment unit leaf>), paint schemes, vehicle skins <vehicle>_<colour words>
       (vehicle: frv, frv_flamer, frv_supply, tank, tank_storm, hellpod, hellpod_rack, shuttle, combat_walker[_emancipator|_lumberer|_breacher]), ammo
       ammo_<pistol|rifle|shotgun>_<calibre>_<abbr> (calibres 9x20mm 12x25mm 13x40mm 5p5x50mm 8x60mm 9x70mm 10g 12g 15x100mm; abbr hp hv ap exp fmj flm pow ss dev rip pla tox suc soc spr snb sab sabhv buc scs bug frag mag magtri slug stun tri fle bir airb ther emp std, + '_alternate' for shotgun alternates),
       boosters booster_<x>_pods / booster_combat_drugs, ship modules super_[orbital_]barrage, constitution.
    P2 faction trees (tag 0x22196D3B: 2 bugs, 3 cyborg, 4 illuminate; tag 0xE2C45BDD: desert/forest/arctic):
       location group id (thin32) -> packages/generated/location_groups/<group>/<faction>;
       region shared package -> <region package>/<faction> (bugs, cyborg, desert; the Illuminate ones are the
       truncated word '/illumin', all 9 regions).
    P3 map1 scenario id -> packages/generated/scenario_settings/<planet setup leaf | gloom | illuminate_rift | ...>.
    P4 galactic presence extra_space_package: packages/content/democracy_space_station_<damaged|destroyed|phase_N>.
    hashes1 (87 zone packages, sorted by an unknown zone path) and their tree4 faction variants are still unnamed."""
    names = c.names if c is not None else known_names()
    facs = ['bugs', 'cyborg', 'illuminate', 'desert', 'arctic', 'forest']
    groups = set()
    gfile = os.path.join(CTX, 'group_names.tsv')
    if os.path.exists(gfile):
        for line in open(gfile, encoding='utf-8'):
            q = line.rstrip('\n').split('\t')
            if len(q) > 1:
                groups.add(q[1])
    leaves, att, setups = set(), set(), set()
    for n in names:
        if n.startswith('packages/generated/location_groups/'):
            groups.add(n.split('/')[3])
        if n.startswith('packages/generated/regions/') and n.count('/') == 3:
            E.lines(f'{n}/{f}' for f in facs + ['illumin'])
        if '/equipment/attachment/' in n:
            att.add(n.rsplit('/', 1)[1])
        if n.startswith('content/level_generation_settings/planet_settings/') or n.startswith('packages/planets/'):
            setups.add(n.rsplit('/', 1)[1])
    E.product([f'packages/generated/location_groups/{g}/' for g in sorted(groups)], facs)
    E.lines(f'packages/generated/deltas/{a}' for a in sorted(att))
    E.lines(f'packages/generated/scenario_settings/{s}' for s in sorted(setups))
    veh = ['frv', 'frv_flamer', 'frv_supply', 'frv_dropoff', 'dropoff_frv', 'tank', 'tank_storm', 'hellpod',
           'hellpod_rack', 'shuttle', 'combat_walker', 'combat_walker_lumberer', 'combat_walker_breacher', 'combat_walker_emancipator', 'emancipator', 'mech', 'exo']
    col = ['forest_camo', 'fire_orange', 'chemical_yellow', 'truth_black', 'urban_grey', 'se_tactical', 'tactical_blue',
           'desert_beige', 'helghan_grey', 'jungle_camo', 'mech_white', 'chief_green', 'siege_brown', 'trench',
           'trench_green', 'racing_black', 'militarum_green', 'future_white', 'helldiver_plus', 'sharp_camo_green',
           'default']
    E.product([f'packages/generated/deltas/{v}_' for v in veh], col)
    cal = {'pistol': ['9x20mm', '12x25mm', '13x40mm'], 'rifle': ['5p5x50mm', '8x60mm', '9x70mm'],
           'shotgun': ['10g', '12g'], 'rocket': ['15x100mm', '15mm']}
    ab = ['hp', 'hv', 'ap', 'exp', 'fmj', 'flm', 'pow', 'ss', 'bug', 'frag', 'mag', 'slug', 'stun', 'tri', 'fle', 'bir',
          'rip', 'pla', 'plm', 'tox', 'thm', 'ter', 'dev', 'sp', 'suc', 'sap', 'air', 'emp', 'he', 'buck', 'sab', 'hvs',
          'sct', 'mtri', 'std', 'soc', 'dsb', 'snb', 'spr', 'buc', 'scs', 'magtri', 'airb', 'ther', 'sabhv']
    E.product([f'packages/generated/deltas/ammo_{t}_{k}_' for t, cs in cal.items() for k in cs], ab,
              ['', '_alt', '_alternate', '2', '2_alternate'])
    for x in ['damaged', 'destroyed', 'final', 'phase_1', 'phase_2', 'phase_3', 'phase_4']:
        E.line(f'packages/content/democracy_space_station_{x}')
    # P5 distant war effect packages (generated_distant_war_effect_settings.package, hash_lookup parent array 5):
    #    packages/generated/distant_war_effects/{shared,bugs_close,cyborgs_close,cyborgs_distant,neutral_close}
    for f in ['bugs', 'cyborgs', 'illuminate', 'neutral', 'dss', 'eagle', 'superearth']:
        for d in ['close', 'distant']:
            E.line(f'packages/generated/distant_war_effects/{f}_{d}')
    E.line('packages/generated/distant_war_effects/shared')
    # P6 singles: scenario_settings/planet_superearth, planet_tutorial_02; videos/video_tutorial_intro_background_loop
    #    (+ bk2 content/videos/tutorial/<same leaf>); packages/content/[hologram_]space_planet_desert_klen_dahth_2
    #    (planet_data mission_planet_[hologram_]unit_package, words of the planet setup); entity packages
    #    packages/content/civilian_shuttle_escape_hatch, packages/generated/loadout/seaf_stim_pistol_01.
    for s in sorted(setups):
        if s.startswith('planet_'):
            w = s[len('planet_'):]
            E.lines((f'packages/content/space_planet_{w}_01', f'packages/content/hologram_space_planet_{w}_01',
                     f'packages/content/space_planet_{w}', f'packages/content/hologram_space_planet_{w}'))
    # P7 game.dll tables (game.dll image): terrain projector registration list = (projector unit, package)
    #    pairs: packages/content/[minimap_]<x>_projector + content/env_shared/assets/terrain_projectors/[generated/
    #    minimap_]<x>_projector for x = bots_enemy_faction, default_se_faction, hive_world_scenario,
    #    factory_city_scenario, super_earth_city_scenario; base environment overrides
    #    packages/content/base_environments_override_se_corp_<corporation> (generated_corporation_logos names).
    #    Video table records {id = thin32(first token) << 32 | thin32(leaf), type, bk2, package}: leaf -> package
    #    packages/generated/videos/video_<leaf> + bk2 content/videos/<dir>/<leaf> (misc_anthem_a, sie_logo,
    #    watch_or_die, news_short_background_loop_a). Kits: armor_kits/mechpilot_cape_01, armorset_super_warbond_7_2.
    for x in ['bots_enemy_faction', 'cyborg_enemy_faction', 'default_se_faction', 'hive_world_scenario',
              'factory_city_scenario', 'super_earth_city_scenario', 'gloom_scenario', 'illuminate_rift_scenario']:
        for p in ['', 'minimap_']:
            E.line(f'packages/content/{p}{x}_projector')
        E.line(f'content/env_shared/assets/terrain_projectors/{x}_projector')
        E.line(f'content/env_shared/assets/terrain_projectors/generated/minimap_{x}_projector')
    for corp in ['strohmann', 'ulterior', 'permacura', 'ampudyne', 'trustor', 'monsolar', 'morgunson', 'superearth']:
        E.line(f'packages/content/base_environments_override_se_corp_{corp}')
    for leaf, d in [('misc_anthem_a', 'ship'), ('sie_logo', 'splash'), ('watch_or_die', 'splash'),
                    ('news_short_background_loop_a', 'ship')]:
        E.line(f'packages/generated/videos/video_{leaf}')
        E.line(f'content/videos/{d}/{leaf}')
    for k in ['mechpilot_cape_01', 'armorset_super_warbond_7_2']:
        E.line(f'packages/generated/armor_kits/{k}')


PREFAB_DIRS = ('content/env_cyborg/prefabs', 'content/env_super_earth/prefabs', 'content/env_super_earth/prefabs/small',
               'content/env_shared/assets/prefabs', 'content/env_bugs/assets/prefabs', 'content/env_illuminate/prefabs',
               'content/env_ship/prefabs', 'content/planet_forest_moor/assets/prefabs',
               'content/planet_forest_moor/assets/prefabs/trees', 'content/env_bugs/assets/prefabs/decals',
               'content/env_super_earth/cities/prefabs')


def unit_names():
    """Known names whose hash is a unit resource of the install (or of the build snapshot without one)."""
    from common import reslist, type_hash
    units = {h for h, _ in reslist([type_hash('unit')])}
    out = set()
    for fn in NAME_FILES:
        if os.path.exists(fn):
            for line in open(fn, encoding='utf-8', errors='replace'):
                p = line.rstrip('\n').split('\t')
                if len(p) >= 3 and p[0] == 'murmur64' and p[1] in units:
                    out.add(p[2])
    return out


def gen_prefabs(c, E):
    """PF1-PF3. Prefabs mostly live in <env>/prefabs/ and are named after what they
    group, not after their units: env_cyborg/prefabs/cy_{crates_NN,crates_medium_01,pr_mg_NN,pr_hmg_01,pr_gunner_01,
    short_turret_01,tall_turret_01,barbwire_{corpse,end,spike}_NN,debris_medium_01},
    env_super_earth/prefabs/se_{rest_spot_NN,rest_area_01,posters_all_01/_random,railing_stack_01,box_barricade_NN,
    hab_railings_01,colony_dumpster_area_01,colony_curb_parking_NN,pr_corpse_NN,pr_generators_01},
    prefabs/small/porch_NN, env_shared/assets/prefabs/scorched_decal_01 (decal_box + scorch material),
    env_bugs/assets/prefabs/gas_smoke. Found with gpuprod (prefab dir x [prefix] x D2 x D2 + endings) and gpusolve
    middle-solve (prefab dir x D2_ x <solved 1-8 bytes> x _01/_02/_prefab: rest_spot, pr_mg, scorched_decal).
    PF1: <unit path>_prefab next to the unit (settlement/buildings/billboard_pole_small_01_prefab).
    PF2: every known prefab leaf stem in every prefab dir, numbers 00-15 and _random/_prefab/_medium/_small/_large.
    PF3: '<pf>_pr_<word>_NN' (pr = placed random?) for every known leaf token, pf in cy/se/il/bug.
    A 4-word gpuprod (prefab dir+prefix x common_ x common_ x D2+_NN) shows the pr families are the biggest group:
    se_pr_{platform_{empty,crates,bridge}_NN,platform_{civilian,military,science}_random_NN,crate_stack_military_NN,
    container_stack_NN,parking_lot_NN,generator_lamp_NN,sandbag_barricade_NN,corpse_{parts,rock_02,random_01},
    helldiver_corpse,seaf_corpse_random_01,hab_garage_NN,wall_props_NN,oil_decal_01}, cy_pr_{crate_stack_NN,
    container_stack(s)_NN,crates_large_NN,corpse_crate_01,head_spike_corpse_NN,flood_light_adjustable_01},
    bug_pr_{corpse_NN,rock_formation_NN/_medium_NN/_small_01,spore_cluster_01,crate_barricade_01};
    decals are <pf>_decal_<words>_NN (env_illuminate/prefabs/il_decal_blood_pool_NN) or <words>_decal_NN;
    small/war_{crates,barrels}_small_01, small/war_corpses_pile_NN; cy_scaffolding_walkway_{crates,barrels}_NN,
    cy_trench_storage_wall_NN, cy_battery_crate_{full,half}, cy_detained_prisoners_bodies_NN.
    Decal subfolder: env_bugs/assets/prefabs/decals/bug_web_decal_NN (gpuprod over guessed decal folders).
    PF5 (size tokens): env_super_earth/cities/prefabs/cities_building_<size>[_NN] (16x8, 16x16, 28x16,
    32x24, 8x8_01, 24x12_01, 32x32_02, 36x12_0N, 12x8x6_0N, 12x8xhigh_01; size = the cities/buildings/<size> folders);
    rule: every size token of known names x cities_building_/cities_ x _00.._10 in that folder. Also
    small/war_concrete_barriers_00, small/storage_small_00, small/war_body_bags_small_00..02 (small/ numbers from
    _00), cities/prefabs/cities_corner_hedge_01.
    PF4: every two known prefab-leaf tokens after <pf>_pr_ / <pf>_decal_ / small/war_, with _NN.
    PF6 size-by-size grammar (gen_prefab_sizes), PF7 size-word folders (gen_prefab_sizewords): shapes from the sibling solve."""
    names = c.names if c is not None else known_names()
    pdirs = prefab_dirs(names)
    stems, toks = set(), set()
    for n in names:
        if n.startswith('content/') and '/prefabs/' in n:
            leaf = n.rsplit('/', 1)[1]
            stems.add(re.sub(r'(_\d+[a-z]?|_random|_prefab)+$', '', leaf))
        if n.startswith('content/') and '/' in n:
            for t in n.rsplit('/', 1)[1].split('_'):
                if t.isalpha() and 2 <= len(t) <= 14:
                    toks.add(t)
    # PF1 only for unit names (a prefab groups units; not textures or other content names)
    E.lines(f'{n}_prefab' for n in sorted(unit_names()) if n.startswith('content/') and not n.endswith('_prefab'))
    ends = [''] + ['_%02d' % i for i in range(16)] + ['_random', '_prefab', '_01_prefab', '_medium_01', '_small_01',
                                                      '_large_01']
    # letter suffixes _NN<a|b|c> on every stem (sibling-solve finds cities_hedge_4x1_01a/_01b/_02a/_02b); letters
    # learned from the index (prefab leaves ending _<digits><letter>) + a, b, c
    letters = prefab_letters(names)
    E.product([d + '/' for d in pdirs], sorted(stems), ends + ['_%02d%s' % (i, x) for i in range(6) for x in letters])
    E.product([f'{d}/{pf}_pr_' for pf in ('cy', 'se', 'il', 'bug') for d in pdirs], sorted(toks), ends[:6])
    ptoks = set()
    for n in names:
        if n.startswith('content/') and '/prefabs/' in n:
            ptoks |= {t for t in n.rsplit('/', 1)[1].split('_') if t.isalpha() and len(t) >= 2}
    ptoks = sorted(ptoks)
    heads = [f'{d}/{pf}_{k}_' for d in pdirs for pf in ('cy', 'se', 'il', 'bug') for k in ('pr', 'decal')]
    heads += ['content/env_super_earth/prefabs/small/war_']
    sizes = set()
    for n in names:
        sizes |= set(re.findall(r'(?<![0-9a-z])(\d+x\d+(?:x[0-9a-z]+)?)m?(?![0-9])', n))
    E.product([f'content/env_super_earth/cities/prefabs/{h}{sz}' for sz in sorted(sizes)
               for h in ('cities_building_', 'cities_', 'cities_building_se_', 'se_building_', 'building_')],
              [''] + ['_%02d' % i for i in range(11)] + ['_%03d' % i for i in range(1, 6)])
    E.product(heads, [a + '_' for a in ptoks], ptoks, ['', '_01', '_02', '_03'])
    gen_prefab_sizes(names, pdirs, E)
    gen_prefab_sizewords(names, pdirs, E)


def prefab_dirs(names):
    """Prefab folders: the hand list + every folder of a known content name with a 'prefabs' segment (the hand
    list misses 7 of 18, e.g. env_super_earth/prefabs/{tiny,decal,medium,large,poi,xl};
    content/env_super_earth/prefabs/tiny/lightpole_tiny_01 was found that way)."""
    pdirs = set(PREFAB_DIRS)
    for n in names:
        if n.startswith('content/') and '/' in n:
            d = n.rsplit('/', 1)[0]
            if re.search(r'/prefabs(/|$)', d) and ' ' not in d:
                pdirs.add(d)
    return sorted(pdirs)


PREFAB_SIZE = re.compile(r'\d+x\d+(?:x[0-9a-z]+)?')        # a size-by-size token: 4x1, 16x8, 12x8x6, 12x8xhigh
PREFAB_TAIL = re.compile(r'\d+[a-z]?|random|prefab')       # trailing tokens cut off a prefab leaf to get its stem
SIZE_WORDS = ('tiny', 'small', 'medium', 'large', 'xl')    # env_super_earth/prefabs/<size word>/<stem>_<size word>_NN


def prefab_letters(names):
    """Letter suffixes after a prefab number (_01a, _02b): a, b, c + every letter seen that way in a prefab leaf."""
    out = {'a', 'b', 'c'}
    for n in names:
        if '/prefabs/' in n:
            m = re.search(r'_\d+([a-z])$', n)
            if m:
                out.add(m.group(1))
    return sorted(out)


def prefab_leaves(names, pdirs):
    """[(dir, leaf tokens)] of every known name in a prefab dir."""
    ps = set(pdirs)
    out = []
    for n in names:
        if n.startswith('content/') and '/' in n:
            d, leaf = n.rsplit('/', 1)
            if d in ps and re.fullmatch(r'[a-z0-9_]+', leaf):
                out.append((d, [t for t in leaf.split('_') if t]))
    return sorted(out)


def prefab_words(toks):
    """A prefab leaf's tokens without its trailing number / letter / random / prefab tokens."""
    t = list(toks)
    while t and PREFAB_TAIL.fullmatch(t[-1]):
        t.pop()
    return t


def gen_prefab_sizes(names, pdirs, E):
    """PF6 size-by-size grammar: <dir>/<words>_<W>x<D>[_NN[a|b|c]].
    Found by the sibling solve, not by a rule: env_super_earth/cities/prefabs/cities_hedge_{1x1,2x1,4x1}_{01,02}{a,b}
    next to cities_corner_hedge_01 (the words of a sibling minus one token, a size, a number, a letter); the same shape
    as cities_building_16x8_01, habs_platform_1x3, se_colony_curb_22x54, g_trafficlight_10mx5m_01a.
    words = the word tokens of every known prefab leaf (size tokens and the number/letter tail removed), as they are
    and with one token dropped; placed in the leaf's own dir. Words of a leaf that held a size go to every prefab dir
    (a sized family found in one folder is tried in the others). sizes = every NxM[xK] token of the index + the grid
    1..8 x 1..8. Ends: '', _00.._05, each with a learned letter (a, b, c)."""
    sizes = set()
    for n in names:
        sizes |= set(re.findall(r'(?<![0-9a-z])(\d+x\d+(?:x[0-9a-z]+)?)m?(?![0-9])', n))
    sizes |= {'%dx%d' % (a, b) for a in range(1, 9) for b in range(1, 9)}
    sizes = sorted(sizes)
    letters = prefab_letters(names)
    ends = [''] + ['_%02d%s' % (i, x) for i in range(6) for x in [''] + letters]
    per_dir = collections.defaultdict(set)
    sized = set()
    for d, toks in prefab_leaves(names, pdirs):
        t = prefab_words(toks)
        had = any(PREFAB_SIZE.fullmatch(x) for x in t)
        w = [x for x in t if not PREFAB_SIZE.fullmatch(x)]
        if not w:
            continue
        var = {'_'.join(w)} | {'_'.join(w[:i] + w[i + 1:]) for i in range(len(w))} if len(w) > 1 else {w[0]}
        per_dir[d] |= var
        if had:
            sized |= var
    for d in pdirs:
        st = sorted(per_dir.get(d, set()) | sized)
        if st:
            E.product([f'{d}/{s}_' for s in st], sizes, ends)


def gen_prefab_sizewords(names, pdirs, E):
    """PF7 size-word folders: <x>/prefabs/<f>/<stem>_<f>_NN with f = the folder's own size
    word (tiny/small/medium/large/xl: hab_medium_00, lightpole_tiny_00, ruins_large_01, hab_xl_04, crates_small_04).
    Found by the sibling solve: prefabs/medium/habstack_medium_01/_02 (a fused word 'hab' + 'stack' no list holds),
    prefabs/tiny/lightpole_tiny_00. Size words = SIZE_WORDS + every prefab subfolder whose name is a token of one of
    its own leaves. Stems = every leaf of a size folder minus the size word and the number tail, + every prefab leaf
    holding a size word (cy_crates_medium_01 -> cy_crates); each stem goes to every size folder of every '.../prefabs'
    parent with that folder's word ('', _00.._10), and bare (porch_01, tire_stack_01 sit in small/ without the word).
    Fused stems (in parents that have size folders): a size-folder stem + a prefab-leaf token, joined with '' or '_'
    (hab + stack -> habstack), _00.._05. So a stem found in one size folder is tried in all the others next round."""
    fw = set(SIZE_WORDS)
    leaves = prefab_leaves(names, pdirs)
    for d, toks in leaves:
        f = d.rsplit('/', 1)[1]
        if d.rsplit('/', 2)[-2] == 'prefabs' and f in toks:
            fw.add(f)
    parents = sorted({d for d in pdirs if d.endswith('/prefabs')})
    has_sf = sorted({d.rsplit('/', 1)[0] for d in pdirs if d.rsplit('/', 1)[1] in fw and d.rsplit('/', 2)[-2] == 'prefabs'})
    stems, sfstems, ptoks = set(), set(), set()
    for d, toks in leaves:
        t = prefab_words(toks)
        ptoks |= {x for x in t if x.isalpha() and len(x) >= 2}
        f = d.rsplit('/', 1)[1]
        w = [x for x in t if x not in fw]
        if not w:
            continue
        if f in fw:
            sfstems.add('_'.join(w))
        if f in fw or len(w) < len(t):
            stems.add('_'.join(w))
    fw, stems, sfstems, ptoks = sorted(fw), sorted(stems), sorted(sfstems), sorted(ptoks - set(fw))
    nn = [''] + ['_%02d' % i for i in range(11)]
    for p in parents:
        for f in fw:
            E.product(f'{p}/{f}/', stems, ['_' + f, ''], nn)
    fused = [a + j + b for a in sfstems for b in ptoks for j in ('', '_') if b not in a.split('_')]
    for p in has_sf:
        for f in fw:
            E.product(f'{p}/{f}/', fused, '_' + f, nn[:7])


if __name__ == '__main__':
    if len(sys.argv) > 2 and sys.argv[1] == 'gen-batch':
        gen_batch(sys.argv[2])
    else:
        {'extract': extract, 'gen': gen, 'big': big, 'groups': groups_crack}[sys.argv[1] if len(sys.argv) > 1 else 'gen']()
