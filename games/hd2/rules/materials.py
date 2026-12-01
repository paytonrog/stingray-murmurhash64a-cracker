"""Name rules for material resources (group "materials").

  python materials.py extract      rebuild context tables in work/hd2/context/materials/ (read-only dumps)
  python materials.py gen [rule..] candidate names on stdout (rules: armor speedtree_textures refs speedtree
                                   siblings terrain unitvocab slots); all rules ~200M lines, ~5 min
  python materials.py gen-batch <file> [rule..]  the same candidates as products for `namehash batch` (gpuloop)
  python materials.py slots        crack unit material-slot names (thin32) with hashprobe -thin -> slot_guesses.tsv
  python materials.py big          write product part files under work/hd2/patterns/ and print commands

Context tables (tab-separated, hashes as 16/8 hex; shared with the other groups):
  resources.tsv       type name, hash                  every material/unit/texture/particles/speedtree/prefab
  materials.tsv       material, parent, slot:texture,...   (material header: parent at 0x18, textures at 0x88)
  unit_materials.tsv  unit, slot thin32, material       (unit header MaterialListOffset at 0x70)
  refs.tsv            material, referrer, referrer type  (8-byte scan of particles / speedtree / prefab)
  speedtree_mats.tsv  speedtree, embedded SpeedTree material name ("<X>_Mat" without "_Mat")
  speedtree_textures.tsv  speedtree, embedded texture file name without ".tga"
  slot_guesses.tsv    slot thin32, guessed slot name     (written by `slots`; thin matches may be chance, the gen
                      rule only emits full 64-bit paths, so a hit confirms the guess)

Rules (leave-one-out recall on the 1,827 named materials of build 26568081; yield = new names on the rule's first run):
  refs       names from references. Stems: texture names minus texture suffix (_nar _mask _normal _nac
             _displacement __array _albedo ...), slot names, names of units / particles / speedtrees using it, parent
             and child materials. Folders: texture folder with textures->materials (or its parent for
             textures_packed), <unit dir>[/materials], folders of the other materials of the same unit, effects
             material folders for particles. dir/[m_]stem{suffix}. Recall 57.7%, 27 new.
             Also: texture endings stripped repeatedly; texture folder .../textures/<sub> also gives
             .../materials/<sub>; a second product drops the first/last token of texture and referrer stems and
             swaps 2-token texture stems; effects folders come from the index (effect_dirs).
  speedtree  a speedtree embeds its SpeedTree material names "<X>_Mat"; resource = <speedtree dir>/materials/m_<x>
             (lower case; X "<tree>_Billboard" -> m_<tree>_billboard; also m_<speedtree base>_billboard). Unnamed
             speedtrees use every known speedtree folder. Also emits speedtree names <dir>/<tree> from their own
             "<tree>_Billboard" material. Recall 5/5, 401 materials + 1 speedtree new.
  siblings   every known material name varied in place: renumber _00.._30, add/strip/replace a variant suffix
             (_gloom _damaged _rubble _emissive _billboard _atlas ...; VAR rebuilt from the index by var_words),
             toggle m_, materials/material/parent folder.
             Recall 26.8% (of those with a named folder neighbour), 17 materials + 37 speedtrees new.
  terrain    <planet>/assets[/variation_*]/terrain_materials/[m_]<biome>_<word>: words from all known terrain
             materials and textures_packed textures, crossed with all planet/variation folders and their biome
             prefixes. Recall 77.7%, 14 new.
  unitvocab  materials of named units: <unit dir>[/materials]/[m_]<stem>, stems = runs of the unit's path tokens,
             common slot words, and local_word / word_local. Recall 77.6%, 30 new (trimmed here; full in `big`).
  armor      content/fac_helldivers/armor/<set>/materials/<slot> (sets: folders of named armor units that use an
             unnamed material; slots of armor units). 137 hits on known sets. Set discovery is armor.py's SETS
             rule.
  speedtree_textures  speedtrees embed their texture file names "<X>_albedo_opacity.tga" (_normal _srasm _depth);
             texture = <speedtree folder>/textures/<X..>. 1,065 texture hits from 17 folders.
  slots      <unit dir>/materials/<slot guess> (and without m_, lower case) for units whose slot thin32 was
             guessed by `slots`; the material resource is usually named exactly like its slot (7,100 of 10,065).
  override   planet override pairs from generated_planet_override_settings: the unknown
             replacement keeps the known resource's leaf (or swaps in a biome token) in the planet's
             assets[/variation_<tag>] folders. 35 hits first run (speedtree materials/textures of moor tundra,
             primordial purple/blue/dead, oasis, magma).
             TODO (GPU job, not a loop rule): sibling solve on the 719 override pairs
             with a named A and an unnamed B (mostly env_shared rocks): 1-8 free characters between a cut of A's leaf
             start and end, in the planet's assets[/variation_*]/rocks|ice folders (gpusolve).
  effects    particle materials and their textures:
             content/effects/{materials,textures}/<cat>/[m_]<w1>[_<w2>][_NN|_nrm|_pack|_atlas...], cat = weapon liquid
             smoke chunks decals glow electricity beams sparks fire explosion noise environment ...; words = top 250
             tokens of known effects names (beams/beacon_beam, electricity/stun_energy_large, textures/sparks/
             spark_long_atlas_02, electricity/electric_noise_01). 1,164 unnamed particle-only materials on 26568081;
             the first product runs (2-3 words) found ~60. ~56M candidates.
  skydome    galaxy-map solar system objects (planet_types_settings unit/material/ring ids, archive
             991393d20071299b): content/art_shared/skydome/{planets,materials/planets,textures/planets}/<w>[_<w2>][_NN]
             [_material|_billboard]: planets/skydome_sun, sun_billboard_01, asteroid_moon, asteroid_belt_01,
             materials/planets/sun_material, ring_<colour> (gray yellow red blue beige default; texture same leaf).
             Words from the index (sky_words). ~0.6M.
  S5 rules (shapes of names from a vocabulary-free sibling solve; all inputs learned from the live index, see the
  section at the end):
  effgrammar content/effects/materials/<cat>/[m_]<stem>[_<NN>|_<grid>][_<blend>][_<mod>][_<NN>]: stems, blends and
             mods (endings, their fused form, u_/v_ + ending) learned per category (blob_03_additive_anglefade_02,
             shockwave_distortion_03_v_fade, distortion_panning_01_large). ~19M.
  gridswap   effects leaves with a grid size: one word before it swapped, any grid size (spike_flash_2x2,
             bug_blood_3x3_decal); number token -> grid size. ~1M.
  shaderswap base shaders: first word swapped, one word put in, stem / effects texture stem + shader ending
             (ship_customization_simple, m_poster_customization_base, scope_targeting_lens_base,
             bird_wing_meshparticles). ~7.7M.
  vista      <root>/assets/vistas/materials/m_{<b>_vista|vista_<b>}_<word>[_NN] (m_vista_primordial_20km_01). ~0.6M.
  propagate  a word seen in <= 2 named leaves put into the sibling stems of its folder, the leaf tried in sibling
             asset folders, its numbers swept (leave-one-out 23% of such names). ~0.06M.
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
import shutil
import struct
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import CONTEXT, WORK, Emit, load_known, murmur64, ordered, reslist, resdump, split, strip_m, type_hash  # noqa: E402

CTX = os.path.join(CONTEXT, 'materials')
PATTERNS = os.path.join(WORK, 'patterns')
TYPES = ['material', 'unit', 'texture', 'particles', 'speedtree', 'prefab']
TH = {t: type_hash(t) for t in TYPES}
TNAME = {v: k for k, v in TH.items()}

TEXSUF = ['_nar', '_mask', '_normal', '_nac', '_displacement', '__array', '_albedo', '_albedo_graded', '_nad', '_mra',
          '_emissive', '_strip_array', '_strip', '_sss', '_ccras', '_base_color', '_bci', '_opacity', '_array',
          '_height', '_data', '_msdf', '_cfd', '___0123', '_color', '_diffuse', '_ao', '_roughness', '_metal', '_n',
          '_d', '_nrm', '_lut', '_id', '_masks', '_alpha', '_bc', '_orm', '_rgh', '_spec', '_detail', '_tiler', '_decal',
          '_srasm', '_depth', '_basecolormetal', '_blurpack', '_pack']
MATSUF = ['', '_standard', '_01', '_02', '_03', '_emissive', '_glass', '_01_standard', '_lod', '_lod1', '_gloom',
          '_damaged', '_decal', '_lit', '_light', '_lights', '_base', '_body', '_rubble', '_broken', '_dark',
          '_destroyed', '_transparent', '_glow', '_low_light', '_fresnel', '_nolight', '_variation', '_alt', '_2', '_b',
          '_billboard', '_desat', '_no_curve', '_armor', '_lens', '_animated', '_no_shadow']
# Hand list of variant endings; var_words() keeps the ones some named material leaf still ends in and adds the endings
# the index shows as in-folder variants (VAR is rebuilt from the live index by Ctx; this is only the seed).
VAR_HAND = ['', '_standard', '_gloom', '_damaged', '_destroyed', '_broken', '_lod', '_lod1', '_decal', '_emissive',
            '_glass', '_rubble', '_gibs', '_corpse', '_dead', '_burnt', '_snow', '_frozen', '_dirty', '_lit', '_unlit',
            '_dark', '_light', '_lights', '_variation', '_alt', '_blue', '_red', '_green', '_yellow', '_white', '_black',
            '_grey', '_gold', '_ivory_legion', '_iron_fleet', '_acid', '_fire', '_ice', '_arctic', '_desert', '_moor',
            '_swamp', '_jungle', '_npc', '_objective', '_transparent', '_fresnel', '_nolight', '_low_light', '_body',
            '_base', '_screen', '_hologram', '_shadow', '_billboard', '_atlas', '_bark', '_tier_1', '_tier_2', '_tier_3',
            '_mat', '_wings', '_legs', '_head', '_eyes', '_teeth', '_skin', '_cloth', '_interior', '_exterior',
            '_simple', '_alpha', '_opaque', '_cutout', '_trim', '_details', '_props', '_metal', '_wood', '_concrete',
            '_glow', '_static', '_anim']
VAR = list(VAR_HAND)
TEXDIR_SWAP = {'textures': ['materials', 'material', ''], 'texture': ['material', 'materials', ''],
               'textures_packed': [''], 'texture_packed': [''], 'decals': ['materials']}
# texture kind folder one level up: .../textures/<sub>/x -> .../materials/<sub>/
KIND_MIRROR = {'textures': ('materials', 'material'), 'texture': ('material', 'materials'),
               'material_strips': ('materials',), 'textures_packed': ('materials',)}
SHADER_DIRS = {'content/art_shared/base_shaders' + x for x in ('', '/hologram', '/props', '/customization',
               '/decals', '/nature', '/unique')} | {'content/effects/base_shaders',
               'content/effects/base_shaders/unique', 'content/effects/materials'}
EFFECT_BASE_DIRS = {'content/effects/materials', 'content/effects/base_shaders', 'content/effects/base_shaders/unique'}
MAXUSERS = 40
MAXPAIRS = 20000                     # stems x folders per material in `refs`


PROD_JOIN = 64   # prod: leading parts are joined only while the joined list stays this short


def prod(E, *parts):
    """E.product with tiny leading parts joined in Python (a folder x ('', 'm_') -> 2 lines), so namehash, which spreads
    a product's FIRST part over its workers, gets a few lines to split. Same candidates in the same order either way.
    Joining stops at PROD_JOIN lines: joining up to 50,000 (as this did) wrote every folder + stem string out in full,
    1.34 GB of gen-batch file a round instead of the parts. Sets and dicts are sorted (ordered)."""
    parts = [p if isinstance(p, list) else list(ordered(p)) for p in parts]
    while len(parts) > 1 and len(parts[0]) * len(parts[1]) <= PROD_JOIN:
        parts[0:2] = [[a + b for a in parts[0] for b in parts[1]]]
    E.product(*parts)


# ---------------------------------------------------------------- extract

def extract():
    os.makedirs(CTX, exist_ok=True)
    tmp = os.path.join(CTX, 'tmp-dump')
    items = reslist(TYPES)
    with open(os.path.join(CTX, 'resources.tsv'), 'w', encoding='utf-8', newline='\n') as f:
        for h, t in items:
            f.write('%s\t%s\n' % (TNAME.get(t, t), h))
    want = [(h, t) for h, t in items if TNAME.get(t) in ('material', 'unit', 'particles', 'speedtree', 'prefab')]
    print('resources', len(items), 'dumping', len(want))
    resdump(want, tmp)
    mats, units, st, sttex = {}, {}, {}, {}
    other = []
    for fn in os.listdir(tmp):
        h, t = fn.split('.')
        b = open(os.path.join(tmp, fn), 'rb').read()
        tn = TNAME.get(t)
        try:
            if tn == 'material':
                n = struct.unpack_from('<I', b, 0x40)[0]
                keys = struct.unpack_from('<%dI' % n, b, 0x88)
                vals = struct.unpack_from('<%dQ' % n, b, 0x88 + 4 * n)
                mats[h] = ('%016x' % struct.unpack_from('<Q', b, 0x18)[0],
                           ','.join('%08x:%016x' % kv for kv in zip(keys, vals)))
            elif tn == 'unit':
                off = struct.unpack_from('<I', b, 0x70)[0]
                m = []
                if off:
                    n = struct.unpack_from('<I', b, off)[0]
                    keys = struct.unpack_from('<%dI' % n, b, off + 4)
                    vals = struct.unpack_from('<%dQ' % n, b, off + 4 + 4 * n)
                    m = list(zip(keys, vals))
                units[h] = m
            else:
                other.append((h, tn, b))
                if tn == 'speedtree':
                    st[h] = sorted(set(x.group(1).decode() for x in re.finditer(rb'([A-Za-z0-9_]+?)_Matl?\x00', b)))
                    sttex[h] = sorted(set(x.decode() for x in re.findall(rb'([A-Za-z0-9_]+)\.tga', b)))
        except struct.error as e:
            print('parse failed', fn, e)
    with open(os.path.join(CTX, 'materials.tsv'), 'w', encoding='utf-8', newline='\n') as f:
        for h, (p, tx) in sorted(mats.items()):
            f.write('%s\t%s\t%s\n' % (h, p, tx))
    with open(os.path.join(CTX, 'unit_materials.tsv'), 'w', encoding='utf-8', newline='\n') as f:
        for u, m in sorted(units.items()):
            for k, v in m:
                f.write('%s\t%08x\t%016x\n' % (u, k, v))
    mset = set(mats)
    with open(os.path.join(CTX, 'refs.tsv'), 'w', encoding='utf-8', newline='\n') as f:
        for h, tn, b in other:
            found = set()
            for o in range(0, len(b) - 7, 4):
                v = '%016x' % struct.unpack_from('<Q', b, o)[0]
                if v in mset:
                    found.add(v)
            for m in sorted(found):
                f.write('%s\t%s\t%s\n' % (m, h, tn))
    with open(os.path.join(CTX, 'speedtree_mats.tsv'), 'w', encoding='utf-8', newline='\n') as f:
        for h, xs in sorted(st.items()):
            for x in xs:
                f.write('%s\t%s\n' % (h, x))
    with open(os.path.join(CTX, 'speedtree_textures.tsv'), 'w', encoding='utf-8', newline='\n') as f:
        for h, xs in sorted(sttex.items()):
            for x in xs:
                f.write('%s\t%s\n' % (h, x))
    shutil.rmtree(tmp)
    print('materials', len(mats), 'units', len(units), 'speedtrees', len(st), 'tables in', CTX)


# ---------------------------------------------------------------- context

class Ctx:
    def __init__(self):
        self.n64, self.n32 = load_known()
        self.res = collections.defaultdict(set)
        for l in open(os.path.join(CTX, 'resources.tsv'), encoding='utf-8'):
            t, h = l.split()
            self.res[t].add(h)
        self.mats = {}
        for l in open(os.path.join(CTX, 'materials.tsv'), encoding='utf-8'):
            h, p, tx = l.rstrip('\n').split('\t')
            self.mats[h] = (p, dict(kv.split(':') for kv in tx.split(',')) if tx else {})
        self.users = collections.defaultdict(list)       # material -> [(referrer, slot thin | 'P' | None)]
        self.units = collections.defaultdict(dict)
        for l in open(os.path.join(CTX, 'unit_materials.tsv'), encoding='utf-8'):
            u, s, m = l.rstrip('\n').split('\t')
            self.units[u][s] = m
            self.users[m].append((u, s))
        for l in open(os.path.join(CTX, 'refs.tsv'), encoding='utf-8'):
            m, r, t = l.rstrip('\n').split('\t')
            self.users[m].append((r, 'P' if t == 'particles' else None))
        self.ref_mats = collections.defaultdict(set)
        for m, us in self.users.items():
            for u, s in us:
                self.ref_mats[u].add(m)
        self.children = collections.defaultdict(list)
        for h, (p, tx) in self.mats.items():
            self.children[p].append(h)
        self.st = collections.defaultdict(list)
        for l in open(os.path.join(CTX, 'speedtree_mats.tsv'), encoding='utf-8'):
            h, x = l.rstrip('\n').split('\t')
            self.st[h].append(x)
        self.unknown = {h for h in self.mats if h not in self.n64}
        VAR[:] = var_words(self)              # module-level VAR (sibling_parts) follows the live index

    def name(self, h):
        return self.n64.get(h)


def var_words(c, min_pair1=8, min_pair2=12):
    """Variant endings for `siblings`, from the index: the VAR_HAND entries that some named material leaf still ends in,
    plus every 1-token (2-token) ending seen on >= min_pair1 (min_pair2) named materials that have an in-folder
    sibling with the same base (x_small next to x / x_large ...). Order: hand entries first, then by count.
    Leave-one-out (1,500 named): the hand list alone rebuilt 496 at 62.9M; 8/12 -> 608-624 at 88M; 5/10 ->
    647-671 at 114M."""
    byd = collections.defaultdict(set)
    for h in c.mats:
        if h in c.n64:
            d, b = split(c.n64[h])
            byd[d].add(strip_m(b))
    ends, pair = set(), collections.Counter()
    for d, cores in byd.items():
        for core in cores:
            t = core.split('_')
            for k in (1, 2):
                if len(t) > k:
                    v = '_' + '_'.join(t[-k:])
                    ends.add(v)
                    if any(x.isdigit() or not x for x in t[-k:]):
                        continue
                    base = '_'.join(t[:-k])
                    if any(o != core and (o == base or o.startswith(base + '_')) for o in cores):
                        pair[v] += 1
    allcores = [core for cores in byd.values() for core in cores]
    out = [''] + [v for v in VAR_HAND if v and (v in ends or any(x.endswith(v) for x in allcores))]
    seen = set(out)
    for v, k in sorted(pair.items(), key=lambda x: (-x[1], x[0])):
        if v not in seen and k >= (min_pair1 if v.count('_') == 1 else min_pair2):
            out.append(v)
            seen.add(v)
    return out


def effect_cats(c):
    """Effects categories <cat> of content/effects/{materials,textures}/<cat>/ from named files (hand list
    entries without a named file are dropped)."""
    cats = collections.Counter()
    for n in c.n64.values():
        m = re.match(r'content/effects/(?:materials|textures)/([^/]+)/', n)
        if m:
            cats[m.group(1)] += 1
    return sorted(cats, key=lambda x: (-cats[x], x))


def effect_dirs(c):
    """Material folders for particle-used materials: content/effects/materials/<cat> for every named effects category
    (texture categories mirrored), every named content/effects/**/materials folder, and the base shader folders."""
    if getattr(c, '_effect_dirs', None) is None:
        o = set(EFFECT_BASE_DIRS) | {'content/effects/materials/' + x for x in effect_cats(c)}
        for n in c.n64.values():
            if n.startswith('content/effects/'):
                d = n.rpartition('/')[0]
                if d.endswith('/materials') or '/materials/' in d:
                    o.add(d)
        c._effect_dirs = o
    return c._effect_dirs


def tex_cores(tb):
    """Texture leaf -> stems: texture endings stripped repeatedly (x_albedo_opacity -> x_albedo -> x), with and without
    a trailing number, original case and lower case, never a trailing '_'."""
    o = set()
    for base in {strip_m(tb), strip_m(tb.lower())}:
        base = base.rstrip('_')
        if not base:
            continue
        o.add(base)
        front = {base}
        while front:
            nxt = set()
            for x in front:
                for s in TEXSUF:
                    if x.endswith(s) and len(x) > len(s):
                        cc = x[:-len(s)].rstrip('_')
                        if cc:
                            nxt.add(cc)
                            nn = re.sub(r'_\d+$', '', cc)
                            if nn:
                                nxt.add(nn)
            nxt -= o
            o |= nxt
            front = nxt
    return o


def dirs_from_tex(td):
    par, _, last = td.rpartition('/')
    o = {td, td + '/materials', par + '/materials'}
    for rep in TEXDIR_SWAP.get(last, []):
        o.add(par + '/' + rep if rep else par)
    seg = td.split('/')                   # .../textures/<sub> -> .../materials/<sub>
    if len(seg) > 2 and seg[-2] in KIND_MIRROR:
        for m in KIND_MIRROR[seg[-2]]:
            o.add('/'.join(seg[:-2] + [m, seg[-1]]))
    return o


def trim_stems(stems):
    """Drop the first or the last token of each stem (x_y_z -> y_z, x_y)."""
    o = set()
    for s in stems:
        t = s.split('_')
        if len(t) > 1:
            for x in ('_'.join(t[1:]), '_'.join(t[:-1])):
                if x and not x.isdigit():
                    o.add(x)
    return o


def swap_stems(stems):
    """Swap the tokens of 2-token stems (shell_4ga -> 4ga_shell; m_shell_4ga_standard has texture 4ga_shell_nac)."""
    o = set()
    for s in stems:
        t = s.split('_')
        if len(t) == 2 and all(t):
            o.add(t[1] + '_' + t[0])
    return o


def dirs_from_unit(ud):
    par = ud.rpartition('/')[0]
    return {ud, ud + '/materials', par + '/materials', ud + '/material', ud + '/textures'}


# ---------------------------------------------------------------- rules

def rule_refs(c, E):
    """refs (module docstring). A second product per material (own MAXPAIRS cap, so the first is never crowded out):
    texture and referrer stems with their first or last token dropped, and 2-token texture stems swapped."""
    n64, n32 = c.n64, c.n32
    edirs = effect_dirs(c)
    for h in sorted(c.unknown):
        p, tex = c.mats[h]
        stems, dirs = set(), set()
        tstems, ustems = set(), set()
        for t in tex.values():
            nm = n64.get(t)
            if nm and 'art_shared/textures' not in nm and 'dummy' not in nm:
                td, tb = split(nm)
                tstems |= tex_cores(tb)
                dirs |= dirs_from_tex(td)
        stems |= tstems
        us = sorted(c.users[h], key=lambda x: x[0] not in n64)[:MAXUSERS]
        for u, s in us:
            if s in n32:
                stems.add(strip_m(n32[s]))
                stems.add(strip_m(n32[s].lower()))
            if u in n64:
                ud, ub = split(n64[u])
                ustems.add(ub)
                ustems.add(re.sub(r'_\d+$', '', ub))
                dirs |= dirs_from_unit(ud)
                if s == 'P':
                    dirs |= edirs
            for m2 in c.ref_mats.get(u, ()):
                if m2 != h and m2 in n64:
                    dirs.add(split(n64[m2])[0])
        if p in n64 and 'base_shaders' not in n64[p] and 'stingray_renderer' not in n64[p]:
            bd, bb = split(n64[p])
            dirs.add(bd)
            stems.add(strip_m(bb))
        for ch in c.children.get(h, []):
            if ch in n64:
                cd, cb = split(n64[ch])
                dirs.add(cd)
                stems.add(re.sub(r'_(standard|\d+)$', '', strip_m(cb)))
        if c.children.get(h) and not c.users[h]:
            dirs |= SHADER_DIRS
        stems |= ustems
        stems.discard('')
        if not stems or not dirs or len(stems) * len(dirs) > MAXPAIRS:
            continue
        dl = [d + '/' for d in sorted(dirs)]
        prod(E, dl, ('', 'm_'), stems, MATSUF)
        extra = (trim_stems(tstems | ustems) | swap_stems(tstems)) - stems
        extra.discard('')
        if extra and len(extra) * len(dirs) <= MAXPAIRS:
            prod(E, dl, ('', 'm_'), extra, MATSUF)


SPEEDTREE_KIND = ('/materials', '/material', '/textures', '/texture')


def speedtree_dirs(c):
    """Speedtree folders: folders of named speedtree resources, and every folder with 'speedtree' in it that holds a
    named file, with trailing materials/textures kind folders stripped (a texture folder is not a speedtree folder;
    content/fallback_resources/missing_speedtree_* is not one either); then every content/<top>[/assets]/speedtrees<sub>."""
    gd = set()
    for h in c.res['speedtree']:
        if h in c.n64 and 'fallback_resources' not in c.n64[h]:
            gd.add(split(c.n64[h])[0])
    for nm in c.n64.values():
        if 'speedtree' in nm and 'fallback_resources' not in nm:
            d = nm.rpartition('/')[0]
            while d.endswith(SPEEDTREE_KIND):
                d = d.rpartition('/')[0]
            if 'speedtree' in d:
                gd.add(d)
    tops, subs = set(), {''}
    for nm in c.n64.values():
        q = nm.split('/')
        if len(q) > 2 and q[0] == 'content':
            tops.add(q[1])
    for d in list(gd):
        m = re.match(r'content/([^/]+)/(.*?)speedtrees(/.*)?$', d)
        if m:
            subs.add(m.group(3) or '')
    for t in tops:
        for mid in ('assets/', ''):
            for sb in subs:
                gd.add('content/%s/%sspeedtrees%s' % (t, mid, sb))
    return sorted(gd)   # a list: callers build product parts from it (set order would change with the hash seed)


def rule_speedtree(c, E):
    n64 = c.n64
    gdirs = None
    stmats = collections.defaultdict(set)              # speedtree -> its materials
    for m, us in c.users.items():
        for u, s in us:
            if u in c.res['speedtree']:
                stmats[u].add(m)
    st_prefixes = {''} | {split(n64[h])[1].split('_')[0] + '_' for h in c.res['speedtree'] if h in n64}
    for h, xs in c.st.items():
        if not (stmats[h] & c.unknown) and h in n64:
            continue
        if h in n64:
            dirs = {split(n64[h])[0]}
            B = split(n64[h])[1]
            toks = B.split('_')
            extra = {B + '_billboard', B + '_atlas', B + '_bark', B}
            for x in xs:
                xl = x.lower()
                for k in (1, 2):
                    tail = '_'.join(toks[-k:])
                    extra.add(xl + '_' + tail)
                    extra.add(xl.replace('_billboard', '_' + tail + '_billboard'))
        else:
            if gdirs is None:
                gdirs = speedtree_dirs(c)
            dirs = gdirs
            extra = set()
            for x in xs:                                # the speedtree's own name from its billboard material
                if x.endswith('_Billboard'):
                    tree = x[:-len('_Billboard')].lower()
                    prod(E, [d + '/' for d in gdirs], st_prefixes, [tree])
        allx = set(xs) | extra
        if not (stmats[h] & c.unknown):
            continue
        dl = sorted(dirs)
        for x in sorted(allx):
            stems = {x, x.lower(), re.sub(r'_\d+$', '', x)}
            prod(E, dl, ('/materials/', '/'), ('m_', ''), stems)


def sibling_parts(name):
    """(dirs with '/', cores) of sibling_variants: the variants are every dir + ('' | 'm_') + core + VAR."""
    d, b = split(name)
    pre = 'm_' if b.startswith('m_') else ''
    core = b[len(pre):]
    cores = {core}
    for v in VAR:
        if v and core.endswith(v):
            cores.add(core[:-len(v)])
    nums = set()
    for cc in list(cores):
        m = re.match(r'^(.*?)(\d+)$', cc)
        if m:
            w = len(m.group(2))
            for i in range(0, 31):
                nums.add(m.group(1) + str(i).zfill(w))
            nums.add(m.group(1).rstrip('_'))
        else:
            for i in range(1, 11):
                nums.add(cc + '_%02d' % i)
    cores |= nums
    par, _, last = d.rpartition('/')
    dirs = {d, par + '/materials', par + '/material', par} if last in ('materials', 'material') else {d, d + '/materials'}
    return [dd + '/' for dd in sorted(dirs)], cores


def sibling_variants(name):
    dirs, cores = sibling_parts(name)
    return {dd + p + cc + v for dd in dirs for cc in cores for p in ('', 'm_') for v in VAR}


def rule_siblings(c, E):
    """One product per known material: dirs x [m_] x cores x VAR. The product keeps the repeats where a core still
    ends in a VAR word (x_gloom + '' = x + _gloom; a few % extra lines)."""
    known = [c.n64[h] for h in c.mats if h in c.n64]
    for k in known:
        dirs, cores = sibling_parts(k)
        prod(E, dirs, ('', 'm_'), cores, VAR)


def terrain_parts(c, big=False):
    n64 = c.n64
    names = [n for n in n64.values() if '/terrain_material' in n or '/textures_packed/' in n or '/texture_packed/' in n]
    dirs, words = set(), set()
    prefixes = collections.defaultdict(set)
    for n in names:
        d, b = split(n)
        if d.endswith('/textures_packed') or d.endswith('/texture_packed'):
            d = d.rpartition('/')[0]
            b = re.sub(r'_(nar|displacement|albedo|albedo_graded|nac|nad|mask|normal|data)$', '', b)
        if not d.endswith('terrain_materials'):
            continue
        dirs.add(d)
        core = strip_m(b)
        t = core.split('_')
        words.add(core)
        for k in (1, 2):
            if len(t) > k:
                prefixes[d].add('_'.join(t[:k]))
                words.add('_'.join(t[k:]))
    planets = set()
    for n in n64.values():
        m = re.match(r'(content/planet_[a-z_]+?)/', n)
        if m:
            planets.add(m.group(1))
    variations = set(re.findall(r'/(variation_[a-z0-9_]+?)/', '\n'.join(n64.values())))
    for p in planets | {'content/env_shared', 'content/env_shared_arctic', 'content/env_shared_desert',
                        'content/env_shared_forest'}:
        for sub in ['/assets/terrain_materials'] + ['/assets/%s/terrain_materials' % v for v in variations]:
            d = p + sub
            dirs.add(d)
            for g in p.split('/')[1].split('_')[1:]:
                prefixes[d].add(g)
    allpre = set()
    for v in prefixes.values():
        allpre |= v
    return dirs, words, prefixes, allpre


def rule_terrain(c, E):
    dirs, words, prefixes, allpre = terrain_parts(c)
    words = sorted(words)
    for d in sorted(dirs):
        pres = [(pre + '_') if pre else '' for pre in sorted(prefixes[d] | {''})]
        prod(E, (d + '/', d + '/m_'), pres, words)


def slot_words(c, n=400):
    sw = collections.Counter()
    for u, m in c.units.items():
        for s in m:
            if s in c.n32:
                sw[strip_m(c.n32[s].lower())] += 1
    for h in c.mats:
        if h in c.n64:
            sw[strip_m(split(c.n64[h])[1])] += 1
    return [w for w, k in sw.most_common(n * 2) if re.fullmatch(r'[a-z0-9_]+', w) and len(w) < 25][:n]


def local_stems(un):
    d, b = split(un)
    toks = b.split('_')
    st = set()
    for i in range(len(toks)):
        for j in range(i + 1, min(len(toks), i + 4) + 1):
            st.add('_'.join(toks[i:j]))
    for comp in d.split('/')[-3:]:
        st.add(comp)
        st |= set(comp.split('_'))
    return {s for s in st if s and not s.isdigit()}


def rule_unitvocab(c, E, ncombo=60):
    generic = slot_words(c)
    for h in sorted(c.unknown):
        dirs, loc = set(), set()
        for u, s in c.users[h][:MAXUSERS]:
            if u in c.n64 and s not in ('P', None):
                dirs |= dirs_from_unit(split(c.n64[u])[0])
                loc |= local_stems(c.n64[u])
        if not dirs:
            continue
        stems = loc | set(generic)
        for a in loc:
            for g in generic[:ncombo]:
                stems.add(a + '_' + g)
                stems.add(g + '_' + a)
        prod(E, [d + '/' for d in sorted(dirs)], ('', 'm_'), stems, ('', '_01', '_standard', '_02'))


def rule_slots(c, E):
    path = os.path.join(CTX, 'slot_guesses.tsv')
    if not os.path.exists(path):
        return
    guess = collections.defaultdict(set)
    for l in open(path, encoding='utf-8'):
        t, nm = l.rstrip('\n').split('\t')
        guess[t].add(nm)
    for u, m in c.units.items():
        if u not in c.n64:
            continue
        ud = split(c.n64[u])[0]
        for s, mh in m.items():
            if mh not in c.unknown or s not in guess:
                continue
            for g in guess[s]:
                for st in {g, g.lower(), strip_m(g), strip_m(g.lower())}:
                    for d in dirs_from_unit(ud):
                        for p in ('', 'm_'):
                            E.line('%s/%s%s' % (d, p, strip_m(st)))


def rule_armor(c, E):
    """Armor piece materials: content/fac_helldivers/armor/<set>/materials/<slot> (slot = m_jacket, m_pants, ...).
    Sets: the set folders of named armor units that use a still-unnamed material (a set found later by armor.py joins
    automatically). Set discovery is armor.py's SETS rule (a speculative set list here, warbond_<n>_<m>,
    warbond_<word>_<n>, <word>_<weight>, would cost 1.8M a round for ~20 unnamed armor materials)."""
    root = 'content/fac_helldivers/armor/'
    armor_units = {u for u in c.units if u in c.n64 and c.n64[u].startswith(root)}
    sets = set()
    for u in armor_units:
        if any(m in c.unknown for m in c.units[u].values()):
            sets.add(c.n64[u][len(root):].split('/')[0])
    if not sets:
        return
    sl = collections.Counter()
    for u, m in c.units.items():
        for s in m:
            if s in c.n32 and (u in armor_units or c.n32[s] in ('m_jacket', 'm_helmet', 'm_pants')):
                sl[c.n32[s]] += 1
    slots = set()
    for u in armor_units:
        for s in c.units[u]:
            if s in c.n32:
                slots.add(c.n32[s])
    slots |= {s for s, k in sl.most_common(60)}
    slots |= {strip_m(s) for s in list(slots)}
    prod(E, ['%s%s/materials/' % (root, st) for st in sorted(sets)], slots)


def rule_speedtree_textures(c, E):
    """A speedtree embeds its source texture file names ("<X>_albedo_opacity.tga", _normal, _srasm, _depth); the
    texture resource is <speedtree folder>/textures/<X..> (case kept, also lower case)."""
    path = os.path.join(CTX, 'speedtree_textures.tsv')
    if not os.path.exists(path):
        return
    names = set()
    for l in open(path, encoding='utf-8'):
        names.add(l.rstrip('\n').split('\t')[1])
    leaves = sorted(names) + [n.lower() for n in sorted(names) if n.lower() != n]
    prod(E, [d + sub + '/' for d in speedtree_dirs(c) for sub in ('/textures', '', '/materials/textures')], leaves)


EFFECT_TAILS = ('', '_01', '_02', '_03', '_04', '_05', '_nrm', '_01_nrm', '_data', '_emissive', '_pack', '_atlas',
                '_atlas_01', '_atlas_02', '_atlas_nrm')


def rule_effects(c, E, nw=250):
    """effects: content/effects/{materials,textures}/<cat>/[m_]<w1>[_<w2>]<tail>, words = the most frequent tokens of
    known content/effects names (materials and textures weighted x3); cat = effect_cats() (named categories)."""
    cnt = collections.Counter()
    for n in c.n64.values():
        if n.startswith('content/effects/'):
            for p in n.split('/')[2:]:
                for t in p.split('_'):
                    if t.isalpha():
                        cnt[t] += 3 if ('/materials/' in n or '/textures/' in n) else 1
    w = [x for x, _ in cnt.most_common(nw)]
    X = w + ['%s_%s' % (a, b) for a in w for b in w]
    pre = [f % cat for cat in effect_cats(c) for f in ('content/effects/materials/%s/', 'content/effects/materials/%s/m_',
                                                     'content/effects/textures/%s/')]
    prod(E, pre, X, EFFECT_TAILS)


RULES = {'armor': rule_armor, 'speedtree_textures': rule_speedtree_textures, 'refs': rule_refs, 'speedtree': rule_speedtree, 'siblings': rule_siblings, 'terrain': rule_terrain,
         'unitvocab': rule_unitvocab, 'slots': rule_slots, 'effects': rule_effects}


def gen(names=None, E=None):
    """Run the rules (all, or the named ones) into E (default: text lines on stdout)."""
    own = E is None
    E = E or Emit()
    c = Ctx()
    for r in names or list(RULES):
        RULES[r](c, E)
    if own:
        E.close()


def gen_batch(path, names=None):
    """The same candidates as `gen`, written as products for `namehash batch` (common.Emit)."""
    E = Emit(path)
    gen(names, E)
    E.close()


# ---------------------------------------------------------------- slot thin cracking

def slots():
    """Guess unknown unit material-slot names: hashprobe -thin against the unknown slot thin32s. Candidates: 1-3
    token joins (with and without m_) of a vocabulary from known slot names, material and unit base names."""
    c = Ctx()
    unknown = set()
    for u, m in c.units.items():
        for s, mh in m.items():
            if s not in c.n32 and mh in c.unknown:
                unknown.add(s)
    tg = os.path.join(CTX, 'slot_targets.tsv')
    with open(tg, 'w', encoding='utf-8', newline='\n') as f:
        for s in sorted(unknown):
            f.write('slot\t32\t%s\n' % s)
    tok = collections.Counter()
    for s in c.n32.values():
        if re.fullmatch(r'[A-Za-z0-9_]+', s) and len(s) < 40:
            for t in s.lower().split('_'):
                tok[t] += 1
    for h in c.mats:
        if h in c.n64:
            for t in split(c.n64[h])[1].split('_'):
                tok[t] += 3
    for h in sorted(c.res['unit']):   # a set: sorted (most_common cut-off below)
        if h in c.n64:
            for t in split(c.n64[h])[1].split('_'):
                tok[t] += 1
    words = [w for w, k in tok.most_common(6000) if w and re.fullmatch(r"[a-z0-9]+", w)]
    top = words[:1500]
    nums = [''] + ['_%02d' % i for i in range(1, 6)] + [str(i) for i in range(1, 4)]
    hp = subprocess.Popen([paths.HASHPROBE, tg, '-thin'], stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE, text=True)

    def emit():
        for a in words:
            for p in ('m_', ''):
                for x in nums:
                    yield p + a + x
        for a in top:
            for b in top:
                for p in ('m_', ''):
                    for x in ('', '_01', '_02'):
                        yield p + a + '_' + b + x
        for a in top[:300]:
            for b in top[:300]:
                for d in top[:300]:
                    yield 'm_' + a + '_' + b + '_' + d
    import threading
    hits = []

    def reader():
        for line in hp.stdout:
            hits.append(line.rstrip('\n').split('\t'))
    th = threading.Thread(target=reader)
    th.start()
    buf = []
    for s in emit():
        buf.append(s)
        if len(buf) >= 100000:
            hp.stdin.write('\n'.join(buf) + '\n')
            buf = []
    hp.stdin.write('\n'.join(buf) + '\n')
    hp.stdin.close()
    th.join()
    hp.wait()
    guesses = collections.defaultdict(set)
    for p in hits:
        if len(p) == 3 and len(p[1]) == 8:
            guesses[p[1]].add(p[2])
    with open(os.path.join(CTX, 'slot_guesses.tsv'), 'w', encoding='utf-8', newline='\n') as f:
        for t, ns in sorted(guesses.items()):
            for nm in sorted(ns):
                f.write('%s\t%s\n' % (t, nm))
    print('unknown slots', len(unknown), 'guessed', len(guesses), '(thin32: some are chance matches; gen confirms)')


# ---------------------------------------------------------------- big searches

def big():
    c = Ctx()
    os.makedirs(PATTERNS, exist_ok=True)
    cmds = []

    def part(name, lines):
        p = os.path.join(PATTERNS, 'materials-part-%s.txt' % name)
        with open(p, 'w', encoding='utf-8', newline='\n') as f:
            for l in sorted(set(lines)):
                f.write((l if l else '<empty>') + '\n')
        return p, len(set(lines))
    # B1 unit folders x slot-word pairs
    udirs = set()
    for h in sorted(c.unknown):
        for u, s in c.users[h]:
            if u in c.n64 and s not in ('P', None):
                udirs |= {d + '/' for d in dirs_from_unit(split(c.n64[u])[0])}
    gw = slot_words(c, 1000 if '--wide' in sys.argv else 300)     # --wide: 1M pairs, ~12G candidates
    pairs = set(gw) | {a + '_' + b for a in gw for b in gw}
    p1, n1 = part('unitdirs', udirs)
    p2, n2 = part('mprefix', ['', 'm_'])
    p3, n3 = part('slotpairs', pairs)
    p4, n4 = part('suffix', ['', '_01', '_standard', '_02'])
    cmds.append(('B1 unit folders x [m_] x slot-word pairs x suffix', n1 * n2 * n3 * n4, [p1, p2, p3, p4]))
    # B2 terrain: folders x [m_] x biome prefix x words
    dirs, words, prefixes, allpre = terrain_parts(c)
    p5, n5 = part('terraindirs', [d + '/' for d in dirs])
    p6, n6 = part('terrainpre', [''] + [p + '_' for p in allpre])
    p7, n7 = part('terrainwords', words | {w + v for w in words for v in ('_01', '_02', '_damaged', '_wet', '_dry')})
    cmds.append(('B2 terrain folders x [m_] x biome prefix x words', n5 * n2 * n6 * n7, [p5, p2, p6, p7]))
    exe = paths.NAMEHASH
    tg = paths.TARGETS
    for title, n, parts in cmds:
        outp = os.path.join(PATTERNS, 'materials-big-%s.tsv' % title.split()[0])
        print('# %s: %.2fG candidates' % (title, n / 1e9))
        print('"%s" product "%s" "%s" 8 %s' % (exe, tg, outp, ' '.join('"%s"' % p for p in parts)))


def rule_override(c=None, E=None):
    """override: the data library's
    generated_planet_override_settings swap a known resource A for an unknown B per planet override <name>
    (moor_shared, glacier_coldrocky, primordial_purple ...). B keeps A's leaf (or swaps/inserts a biome token) in the
    planet's folders: content/<planet>/assets[/variation_<tag>]/<A's short folder>/... e.g.
    env_shared_forest/assets/speedtrees/grasslands/materials/X -> planet_forest_moor/assets/variation_tundra/
    speedtrees/materials/X. 35 hits first run (~3M candidates); the ~600 rock-material overrides are not cracked."""
    import glob as _glob
    import gzip as _gzip
    import json as _json
    from common import ROOT as _ROOT
    n64, _ = load_known()
    snap = os.path.join(paths.SNAPSHOT, 'datalib-decoded')
    pairs = []
    for f in _glob.glob(os.path.join(snap, 'generated_planet_override_settings.*.json.gz')):
        for e in _json.load(_gzip.open(f, 'rt')):
            for o in e['value']['overrides']:
                for r in o['resources']:
                    pairs.append((o['name'], r['type'], r['replace'], r['replace_with']))
    nm = lambda x: x if not x.startswith('0x') else n64.get(x[2:])  # noqa: E731
    dirs_all = set()
    for n in n64.values():
        p = n.split('/')
        if len(p) > 2 and p[0] == 'content' and p[1].startswith(('planet_', 'env_')):
            dirs_all.add('/'.join(p[:2]))
    tok2root = collections.defaultdict(set)
    for r in dirs_all:
        for t in r.split('/')[1].split('_')[1:]:
            tok2root[t].add(r)
    subs = ['assets', 'assets/rocks', 'assets/rocks/materials', 'assets/materials', 'assets/terrain_materials',
            'assets/terrain_materials/textures_packed', 'assets/speedtrees', 'assets/speedtrees/materials',
            'assets/speedtrees/textures', 'assets/textures', 'materials']
    biomes = {'neutral', 'northern', 'utah', 'arctic', 'sandy', 'forest', 'moor', 'swamp', 'savanna', 'desert'}
    for name, typ, a, b in pairs:
        A, B = nm(a), nm(b)
        if not A or B or not b.startswith('0x'):
            continue
        toks = [t for t in name.split('_') if t]
        ad, al = A.rsplit('/', 1)
        pre = 'm_' if al.startswith('m_') else ''
        core = al[len(pre):]
        ct = core.split('_')
        dirs = {ad, ad.rsplit('/', 1)[0]} | {ad.replace('neutral', t) for t in toks}
        for t in toks:
            for r in tok2root.get(t, ()):
                for s in subs:
                    dirs.add(r + '/' + s)
                    for t2 in toks:
                        dirs.add(('%s/assets/variation_%s/%s' % (r, t2, s.replace('assets/', '').replace('assets', ''))
                                  ).rstrip('/'))
        tags = set(toks) | {name}
        leaves = {core}
        for tg in tags:
            leaves |= {tg + '_' + core, core + '_' + tg}
            leaves |= {'_'.join(ct[:i] + [tg] + ct[i:]) for i in range(1, len(ct))}
            leaves |= {'_'.join(ct[:i] + [tg] + ct[i + 1:]) for i, x in enumerate(ct) if x in biomes}
        prod(E, [d + '/' for d in sorted(dirs)], ({pre, '', 'm_'} if typ == 'material' else {''}), leaves)


RULES['override'] = rule_override

# Seed words; sky_words() keeps those still found in a named skydome leaf and adds the leaf tokens / token pairs.
SKY_WORDS_HAND = ('sun moon ring rings planet gasgiant gas_giant asteroid asteroids belt asteroid_belt asteroid_moon star '
                  'comet nebula black_hole blackhole earth earthsized arctic desert forest ice lava rock rocky gas skydome '
                  'billboard sun_billboard galaxy station cloud clouds atmosphere aurora corona glow flare halo').split()
SKY_COLOURS = ('gray grey yellow red blue beige default white black green purple orange brown pink cyan teal dark '
               'light pale gold golden ice icy blue_white red_dwarf white_dwarf').split()
SKY_ROOT = 'content/art_shared/skydome/'


def sky_words(n64):
    """SKY_WORDS from the live index: tokens and adjacent token pairs of named content/art_shared/skydome/ leaves
    (no digits, no texture endings), plus the SKY_WORDS_HAND entries that occur in some named skydome leaf
    (isosphere_planet / isosphere_moon are in no fixed list)."""
    leaves = [n.rpartition('/')[2] for n in n64.values() if n.startswith(SKY_ROOT)]
    skip = {'albedo', 'normal', 'mask', 'lut', 'material'}
    words = set()
    for b in leaves:
        t = [x for x in b.split('_') if x and not x.isdigit() and x not in skip]
        for i in range(len(t)):
            words.add(t[i])
            if i + 1 < len(t):
                words.add(t[i] + '_' + t[i + 1])
    words |= {w for w in SKY_WORDS_HAND if any(w in b for b in leaves)}
    return sorted(words)


def rule_skydome(c, E):
    """skydome: see module docstring (solar system objects under content/art_shared/skydome/). Words: sky_words().
    Open on build 26568081: 73 unnamed planet-type materials of generated_planet_types_settings (parent material
    769ea653b5a7641f has 19 unnamed children) and unit 4a4844c8a4034b70."""
    words = sky_words(c.n64)
    dirs = ['content/art_shared/skydome/planets/', 'content/art_shared/skydome/materials/planets/',
            'content/art_shared/skydome/textures/planets/']
    nums = ['', '_01', '_02', '_03', '_04', '_05']
    tails = ['', '_material', '_billboard', '_albedo', '_normal', '_mask']
    stems = [a + ('_' + b if b else '') for a in words + ['skydome_' + w for w in words]
             for b in [''] + words + SKY_COLOURS]
    prod(E, dirs, stems, nums, tails)


RULES['skydome'] = rule_skydome


def rule_rock_override(c=None, E=None):
    """rock_override: planet-override packages are
    packages/generated/planet_overrides/<override name> (all 44; archive id = their hash); the override texture
    swaps (dummy_rock_* / dummy_weathering_*) name per-planet rock textures
    content/<planet root>/assets[/variation_<tag>]/{rocks/textures,terrain_materials/texture[s]_packed}/
    <biome>[_rock]_{detail,weathering}[_01]_{albedo_array,normal_array,albedo_graded,nar} (moor variation_arid,
    swamp_weathering, moor/primordial_rock_weathering, planet_superearth .../texture_packed/superearth_weathering).
    Rock materials named after their texture stem with rock_ inserted: northern/materials/m_rock_peak_01; rock
    parents <rock folder>/materials/m_<biome>_rock_parent (arctic in northern, sandy in utah, oasis in smooth),
    cave/stalactites/materials/cave_stalactites_parent; planet_desert_magma/assets/geysers/materials/m_magma_geysers.
    Narrowed: package lines only for unnamed packages; the texture product only for the dummy kinds (rock
    detail / weathering) that still have an unnamed replacement, and nothing when none is left."""
    import glob as _glob
    import gzip as _gzip
    import json as _json
    from common import ROOT as _ROOT
    n64, _ = load_known()
    snap = os.path.join(paths.SNAPSHOT, 'datalib-decoded')
    open_kinds = set()                # 'rock' / 'weathering': dummy swaps whose replacement is still unnamed
    for f in _glob.glob(os.path.join(snap, 'generated_planet_override_settings.*.json.gz')):
        for e in _json.load(_gzip.open(f, 'rt')):
            for o in e['value']['overrides']:
                pk = 'packages/generated/planet_overrides/%s' % o['name']
                if '%016x' % murmur64(pk) not in n64:
                    E.line(pk)
                for r in o['resources']:
                    a, b = r['replace'], r['replace_with']
                    A = n64.get(a[2:].zfill(16)) if a.startswith('0x') else a
                    if r['type'] == 'texture' and A and 'dummy_' in A and b.startswith('0x') \
                            and b[2:].zfill(16) not in n64:
                        open_kinds.add('weathering' if 'weathering' in A else 'rock')
    if not open_kinds:
        return
    roots = set()
    for n in n64.values():
        p = n.split('/')
        if len(p) > 3 and p[0] == 'content' and p[1].startswith(('planet_', 'env_')):
            roots.add(p[1])
    biomes = sorted({t for r in roots for t in r.split('_')[1:]} | {'superearth', 'forest', 'moss', 'rock'})
    vars_ = [''] + ['variation_%s/' % b for b in biomes]
    subs = ['rocks/textures/', 'terrain_materials/textures_packed/', 'terrain_materials/texture_packed/',
            'weathering/', 'textures/']
    stems, tails = [], []             # only the kinds whose targets are still open (build 26568081: rock only, 4 targets)
    if 'rock' in open_kinds:
        stems += ['rock_detail', 'rock_detail_01', 'detail_01']
        tails += ['_albedo_array', '_normal_array']
    if 'weathering' in open_kinds:
        stems += ['rock_weathering', 'weathering']
        tails += ['_albedo_graded', '_nar']
    prod(E, ['content/%s/assets/' % r for r in sorted(roots)], vars_, subs, [b + '_' for b in biomes], stems, tails)


RULES['rock_override'] = rule_rock_override


# ---------------------------------------------------------------- S5: shapes from the sibling solve
# The vocabulary-free sibling solve found material names no rule above could build: effect materials
# with a new ending on a known stem (halo_01_additive_quarter, blob_03_additive_anglefade[_02|_05], flare_01_anglefade,
# shockwave_distortion_03_v_fade, distortion_panning_01_large), a word and a grid size swapped (dirt_flash_2x2 ->
# spike_flash_2x2, bug_web_2x2_decal -> bug_blood_3x3_decal), base shaders that are another shader with its first
# word swapped / one word put in / a known shader ending (weapon_customization_simple -> ship_customization_simple,
# helldiver_customization_base -> m_poster_customization_base, scope_lens_base -> scope_targeting_lens_base,
# texture bird_wing_mask -> bird_wing_meshparticles), vista materials (m_vista_primordial_20km_01) and one-off words
# (sandfall, signage, halo). The rules below learn their words, endings and sizes from the live index, so each new
# name widens them; `propagate` carries a word seen in only one or two leaves to the sibling stems / folders.
GRID = re.compile(r'\d+x\d+$')


def index_vocab(c, n=None):
    """Tokens of every known name (n64 + n32), most frequent first, from c (like textures.tokens(), but from the Ctx
    so a holdout sees its own index)."""
    if getattr(c, '_vocab', None) is None:
        cnt = collections.Counter()
        for x in list(c.n64.values()) + list(c.n32.values()):
            for t in re.split(r'[^a-z0-9]+', x.lower()):
                if t and len(t) <= 24:
                    cnt[t] += 1
        c._vocab = [t for t, _ in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))]
    v = c._vocab
    return v if n is None else v[:n]


def alpha_vocab(c, n):
    return [t for t in index_vocab(c, n * 2) if t.isalpha() and len(t) > 1][:n]


def content_vocab(c):
    """Alphabetic tokens (2+ letters) of the folder and leaf names of every known content/ path, most frequent first
    (~3,900 on build 26568081; the thin32 names, which make most of index_vocab, are left out)."""
    if getattr(c, '_cvocab', None) is None:
        cnt = collections.Counter()
        for n in c.n64.values():
            if n.startswith('content/'):
                for p in n.split('/')[1:]:
                    for t in set(p.split('_')):
                        if t.isalpha() and len(t) > 1:
                            cnt[t] += 1
        c._cvocab = [t for t, _ in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))]
    return c._cvocab


def effect_leaves(c, kind):
    """{cat: set of leaves} of named content/effects/<kind>/<cat>/<leaf> (kind materials / textures)."""
    out = collections.defaultdict(set)
    pre = 'content/effects/%s/' % kind
    for n in c.n64.values():
        if n.startswith(pre):
            p = n[len(pre):].split('/')
            if len(p) == 2 and p[1]:
                out[p[0]].add(p[1])
    return out


def is_num(t):
    return t.isdigit() or bool(GRID.match(t))


def grid_tokens(c):
    """Grid sizes of effects names (2x2, 1x3 ...) and the square sizes 1x1 .. NxN up to the largest side seen (at
    least 4): bug_web_2x2_decal -> bug_blood_3x3_decal."""
    g, side = set(), 4
    for n in c.n64.values():
        if n.startswith('content/effects/'):
            for t in n.rpartition('/')[2].split('_'):
                if GRID.match(t):
                    g.add(t)
                    side = max([side] + [int(x) for x in t.split('x')])
    return sorted(g | {'%dx%d' % (i, i) for i in range(1, side + 1)})


def effgrammar_parts(c):
    """Per effects material category: (prefixes, stems, nums, blends, mods, gmods) of the grammar
    <stem>[_<NN>|_<grid>][_<blend>][_<mod>][_<NN>].
    stems  = the tokens before the first number / grid token of every named leaf (all token prefixes for a leaf
             without one), texture stems of content/effects/textures/<cat> (endings and numbers dropped), and
             2-token thin32 names whose first token is a 1-token stem (distortion + distortion_panning)
    blends = first token after the number of >= 4 named effects material leaves (additive, pivot, emissive, half ...)
    mods   = the tail after the number (and after the blend), every token suffix of it, the tail after a stem that is
             itself a named leaf (glow_square + _low_lum, blob_tracer_dot + _angle_fade), the fused form of a 2-token
             tail (anglefade) and u_ / v_ + a 1-token tail (v_fade); per category, and all categories' mods as gmods
    nums   = 01 .. max(05, largest seen + 1) and the grid sizes"""
    mats, texs = effect_leaves(c, 'materials'), effect_leaves(c, 'textures')
    grids = grid_tokens(c)
    firsts = collections.Counter()
    parsed = {}
    for cat, leaves in mats.items():
        rows = []
        for lf in leaves:
            t = strip_m(lf).split('_')
            g = next((i for i, x in enumerate(t) if i and is_num(x)), None)
            rows.append((t, g))
            if g is not None and g + 1 < len(t) and t[g + 1].isalpha():
                firsts[t[g + 1]] += 1
        parsed[cat] = rows
    blends = {w for w, k in firsts.items() if k >= 4}
    out, allmods = {}, set()
    texstem = {}
    for cat, leaves in texs.items():
        s = set()
        for lf in leaves:
            for x in tex_cores(lf):
                x = re.sub(r'(_\d+)+$', '', x)
                if x and not x[0].isdigit():
                    s.add(x)
        texstem[cat] = s
    n32c = collections.defaultdict(set)
    for x in c.n32.values():
        if re.fullmatch(r'[a-z]+_[a-z]+', x):
            a, b = x.split('_')
            n32c[a].add(x)
    for cat, rows in parsed.items():
        stems, mods, top = set(), set(), 1
        names = {'_'.join(t) for t, g in rows}
        for t, g in rows:
            if g is None:
                for k in range(1, len(t) + 1):
                    stems.add('_'.join(t[:k]))
                    if k < len(t) and '_'.join(t[:k]) in names:
                        mods.add('_'.join(t[k:]))
                continue
            stems.add('_'.join(t[:g]))
            if t[g].isdigit():
                top = max(top, int(t[g]))
            tail = t[g + 1:]
            while tail and tail[-1].isdigit():
                tail = tail[:-1]
            if tail and tail[0] in blends:
                tail = tail[1:]
            for j in range(len(tail)):
                mods.add('_'.join(tail[j:]))
        stems |= texstem.get(cat, set())
        for s in list(stems):
            if '_' not in s:
                stems |= n32c.get(s, set())
        for m in list(mods):
            p = m.split('_')
            if len(p) == 2:
                mods.add(p[0] + p[1])
            if len(p) == 1 and m.isalpha():
                mods |= {'u_' + m, 'v_' + m}
        mods.discard('')
        allmods |= mods
        nums = ['%02d' % i for i in range(1, max(5, top + 1) + 1)] + grids
        pre = ['', 'm_'] if any(lf.startswith('m_') for lf in mats[cat]) else ['']
        out[cat] = (pre, stems, nums, mods)
    return out, sorted(blends), allmods


def rule_effgrammar(c, E):
    """effgrammar (S5): content/effects/materials/<cat>/[m_]<stem>[_<NN>|_<grid>][_<blend>][_<mod>][_<NN>] from
    effgrammar_parts (all learned from the index). Two products per category: the category's own mods with blend and
    trailing number, and every category's mods (gmods) without them."""
    parts, blends, gmods = effgrammar_parts(c)
    bl = [''] + ['_' + b for b in blends]
    trail = ['', '_01', '_02', '_03', '_04', '_05']
    for cat in sorted(parts):
        pre, stems, nums, mods = parts[cat]
        if not stems:
            continue
        head = ['content/effects/materials/%s/%s' % (cat, p) for p in pre]
        nl = [''] + ['_' + x for x in nums]
        prod(E, head, sorted(stems), nl, bl, [''] + ['_' + m for m in sorted(mods)], trail)
        other = sorted(gmods - mods)
        if other:
            prod(E, head, sorted(stems), nl, ['_' + m for m in other])


def rule_gridswap(c, E):
    """gridswap (S5): every named effects leaf (materials, textures, any folder) with a grid size token: one token
    before the grid swapped for a content word (content_vocab), the grid for any grid size, the rest kept or dropped
    (dirt_flash_2x2 -> spike_flash_2x2, bug_web_2x2_decal -> bug_blood_3x3_decal); and every number token of an
    effects material leaf replaced by a grid size (dirt_spray_02 -> dirt_spray_2x2)."""
    grids = grid_tokens(c)
    voc = sorted(content_vocab(c))
    for n in sorted(set(c.n64.values())):
        if not n.startswith('content/effects/'):
            continue
        d, lf = split(n)
        t = lf.split('_')
        gs = [i for i, x in enumerate(t) if GRID.match(x)]
        if gs:
            g = gs[0]
            rest = '_'.join([''] + t[g + 1:])
            for i in range(g):
                E.product(['%s/%s' % (d, ''.join(x + '_' for x in t[:i]))], voc,
                     ['_'.join([''] + t[i + 1:g] + [x]) for x in grids], sorted({rest, ''}))
        elif n.startswith('content/effects/materials/'):
            for i, x in enumerate(t):
                if i and x.isdigit():
                    E.product(['%s/%s' % (d, ''.join(y + '_' for y in t[:i]))], grids,
                              sorted({'_'.join([''] + t[i + 1:]), ''}))


SHADER_ROOTS = ('content/art_shared/base_shaders', 'content/effects/base_shaders')


def shader_names(c):
    """Named materials under the base shader roots: [(dir, leaf)]."""
    out = []
    for h in c.mats:
        n = c.n64.get(h)
        if n and n.startswith(SHADER_ROOTS):
            out.append(split(n))
    return sorted(set(out))


def rule_shaderswap(c, E):
    """shaderswap (S5): base shader names from other base shaders, in the shader's own folder (content words) and in
    every named shader folder of the same root (shader words):
      first word swapped     weapon_customization_simple -> ship_customization_simple; helldiver_customization_base
                             -> m_poster_customization_base (base_shaders/, m_ toggled)
      one word put in        scope_lens_base -> scope_targeting_lens_base
      stem + shader ending   leading tokens of a shader, or a content/effects/textures stem (bird_wing_mask), + the
                             last 1-2 tokens of any shader (_meshparticles, _simple_emissive, _lens_base, _doublesided)
    content words = content_vocab (~3,900); shader words = the tokens of shader leaves. The word lists are a middle
    part of each product (E.product, not prod: merging them into the folder part makes a 350 MB batch file)."""
    sh = shader_names(c)
    if not sh:
        return
    big = sorted(content_vocab(c))
    sw, ends, stems = set(), set(), set()
    dirs = collections.defaultdict(set)
    for d, lf in sh:
        t = strip_m(lf).split('_')
        sw |= {x for x in t if x.isalpha()}
        for k in (1, 2):
            if len(t) > k:
                ends.add('_' + '_'.join(t[-k:]))
        for k in range(1, len(t)):
            stems.add('_'.join(t[:k]))
        dirs[next(r for r in SHADER_ROOTS if d.startswith(r))].add(d)
    sw = sorted(sw)
    rests = collections.defaultdict(set)         # first-word swap: one product per folder, rests of its shaders
    rroot = collections.defaultdict(set)
    for d, lf in sh:
        root = next(r for r in SHADER_ROOTS if d.startswith(r))
        t = strip_m(lf).split('_')
        if len(t) > 1:
            rests[d].add('_'.join([''] + t[1:]))
            rroot[root].add('_'.join([''] + t[1:]))
        for i in range(1, len(t)):
            h = ''.join(x + '_' for x in t[:i])
            E.product([d + '/' + h, d + '/m_' + h], big, ['_'.join([''] + t[i:])])
    for d, rs in sorted(rests.items()):
        E.product([d + '/', d + '/m_'], big, sorted(rs))
    for root, rs in sorted(rroot.items()):
        prod(E, [x + '/' + p for x in sorted(dirs[root]) for p in ('', 'm_')], sw, sorted(rs))
    for root, ds in dirs.items():
        st = set(stems)
        if root == 'content/effects/base_shaders':
            for cat, leaves in effect_leaves(c, 'textures').items():
                for lf in leaves:
                    for x in tex_cores(lf):
                        x = re.sub(r'(_\d+)+$', '', x)
                        if x and not x[0].isdigit():
                            st.add(x)
        prod(E, [x + '/' + p for x in sorted(ds) for p in ('', 'm_')], sorted(st), sorted(ends))


def rule_vista(c, E):
    """vista (S5): vista materials <root>/assets/vistas[/<sub>]/materials/m_{<b>_vista|vista_<b>}_<word>[_NN] (and the
    vista unit <root>/assets/vistas/<same leaf without m_>): m_oasis_vista_6km_01, m_vista_primordial_20km_01,
    m_arctic_vista_necropolis_02. words = what follows vista / the biome in named vista leaves (necropolis, mountains,
    archipelago, 6km ...) and <n>km for n 1..30 (tokenedit's number+unit idea, kept to this folder); biomes = the
    tokens of the root folder and of the named vista prefixes; roots = every planet_* / env_shared* root."""
    words, biomes, vdirs = set(), set(), set()
    roots = set()
    for n in c.n64.values():
        p = n.split('/')
        if len(p) > 3 and p[0] == 'content' and p[1].startswith(('planet_', 'env_shared')):
            roots.add(p[1])
        if '/vistas/' not in n or not n.startswith('content/'):
            continue
        d, lf = split(n)
        if d.endswith('/textures'):
            continue
        if d.endswith('/materials'):
            vdirs.add(d)
        t = [x for x in strip_m(lf).split('_') if x]
        if 'vista' not in t:
            continue
        v = t.index('vista')
        rest = t[v + 1:]
        if v == 0 and rest:
            biomes.add(rest[0])
            rest = rest[1:]
        else:
            biomes |= set(t[:v])
        while rest and rest[-1].isdigit():
            rest = rest[:-1]
        for j in range(len(rest)):
            words.add('_'.join(rest[j:]))
            words.add('_'.join(rest[:j + 1]))
    words |= {'%dkm' % i for i in range(1, 31)}
    words.discard('')
    nums = [''] + ['_%02d' % i for i in range(1, 6)]
    wl = sorted(words)
    for r in sorted(roots):
        bs = sorted({x for x in r.split('_')[1:] if x.isalpha() and x != 'shared'} | biomes)
        ds = {'content/%s/assets/vistas/materials' % r} | {d for d in vdirs if d.startswith('content/%s/' % r)}
        stems = ['m_%s_vista_' % b for b in bs] + ['m_vista_%s_' % b for b in bs]
        prod(E, [d + '/' for d in sorted(ds)], stems, wl, nums)
        prod(E, ['content/%s/assets/vistas/' % r], [s[2:] for s in stems], wl, nums)


def rare_tokens(names, maxc=2):
    """Leaf tokens (no numbers) that occur in at most maxc named leaves of `names`."""
    cnt = collections.Counter()
    for n in names:
        for t in set(n.rpartition('/')[2].split('_')):
            cnt[t] += 1
    return {t for t, k in cnt.items() if k <= maxc and t and not t.isdigit()}


def propagate_parts(names, allnames, kinds=('materials', 'material', 'textures', 'texture', 'material_strips')):
    """For `propagate` (also used by textures.py): yields product parts.
    For a named leaf L (of `names`) in folder F with a rare word w (token in <= 2 named leaves of `allnames`: the
    tokenedit jobs already carry every word seen twice or more everywhere) at token i:
      - into sibling stems: every other leaf L' of F with w put before / in place of its token i (and as first word)
        (t_spark_streak_01 -> t_<sibling>, halo_01_additive_quarter -> halo_<rest of a sibling>)
      - into sibling folders: L itself in <P>/<A'>/<kind> for every named sibling asset folder A' of F = <P>/<A>/<kind>
        (frv/textures/newlights_nac -> frv_heavy/textures/newlights_nac)
      - renumbered: a number token of L swept 00..12 (chemtrails_01 -> chemtrails_00, _02 ...)"""
    names = [n for n in names if n.startswith('content/') and re.fullmatch(r'[a-z0-9_/]+', n)]
    rare = rare_tokens([n for n in allnames if n.startswith('content/')])
    byd = collections.defaultdict(set)
    for n in names:
        d, lf = split(n)
        byd[d].add(lf)
    sib = collections.defaultdict(set)          # <P>|<kind> -> asset folders <P>/<A>/<kind>
    for d in byd:
        s = d.split('/')
        if len(s) > 3 and s[-1] in kinds:
            sib[('/'.join(s[:-2]), s[-1])].add(d)
    for d, leaves in byd.items():
        ls = sorted(leaves)
        s = d.split('/')
        others = sorted(sib.get(('/'.join(s[:-2]), s[-1]), ())) if len(s) > 3 else []
        for lf in ls:
            t = lf.split('_')
            ws = [(i, x) for i, x in enumerate(t) if x in rare]
            if not ws:
                continue
            for i, w in ws:
                ins, rep = set(), set()
                for o in ls:
                    if o == lf:
                        continue
                    u = o.split('_')
                    ins.add('_'.join(u[:i] + [w] + u[i:]) if i <= len(u) else None)
                    if i < len(u):
                        rep.add('_'.join(u[:i] + [w] + u[i + 1:]))
                    ins.add(w + '_' + o)
                cand = sorted(x for x in (ins | rep) if x and x not in leaves)
                if cand:
                    yield [d + '/'], cand
            if others:
                yield [o + '/' for o in others if o != d], [lf]
            for i, x in enumerate(t):
                if i and x.isdigit():
                    wd = len(x)
                    yield ['%s/%s' % (d, ''.join(y + '_' for y in t[:i]))], \
                        sorted({str(k).zfill(wd) for k in range(13)}), ['_'.join([''] + t[i + 1:])]


def rule_propagate(c, E):
    """propagate (S5): propagate_parts over the named materials."""
    names = [c.n64[h] for h in c.mats if h in c.n64]
    for parts in propagate_parts(names, set(c.n64.values())):
        prod(E, *parts)


RULES.update({'effgrammar': rule_effgrammar, 'gridswap': rule_gridswap, 'shaderswap': rule_shaderswap,
              'vista': rule_vista, 'propagate': rule_propagate})


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'gen'
    if cmd == 'extract':
        extract()
    elif cmd == 'gen':
        gen(sys.argv[2:])
    elif cmd == 'gen-batch':
        gen_batch(sys.argv[2], sys.argv[3:])
    elif cmd == 'slots':
        slots()
    elif cmd == 'big':
        big()
    else:
        print(__doc__)
