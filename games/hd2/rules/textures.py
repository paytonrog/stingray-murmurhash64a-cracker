#!/usr/bin/env python3
"""Name rules for texture resources (and the materials they reveal on the way).

  python textures.py extract   # material -> texture slots, unit -> material slots, unit -> textures, speedtree ->
                               # materials, archives (read-only, from the install + snapshot) into context/textures/
  python textures.py gen       # candidates on stdout (current known names are read fresh) -> | hashprobe
  python textures.py gen-batch <file>  # the same candidates as products for `namehash batch` (gpuloop uses this)
  python textures.py slots     # crack unresolved unit material-slot thin hashes (prints candidates for hashprobe -thin)
  python textures.py big       # write part files for the product tool and print the commands

Context (from extract): every material's texture slots (filediver layout: header 0x88, NumTextures u32 slot thin
hashes, then u64 texture hashes); every unit's material map (count, thin slot keys = DCC material names, material
hashes); textures that units reference directly (terrain tiles: offset 1028 = <unit>_mat0, offset 540 = <unit>_hmap);
speedtree -> material links; resource archives from the snapshot.

Rules (recall = leave-one-out on named data; hits = first run on build 26568081):
  MAT0      known terrain unit (or any known unit with direct texture refs) + _mat0 / _hmap.  1,860 hits (932 mat0 +
            928 hmap) the first time ~930 terrain units were named. Follows the unit names for free.
  MAT       material folder variants (materials -> textures / textures_packed / texture_packed, parent, self) x base
            variants of the material name (m_ stripped, one token dropped, leading/trailing tokens dropped) and of
            named sibling textures' stems x the suffixes learned for each missing slot (base_data -> _nac,
            id_masks_array -> __array, normal_xy_ao_rough_map -> _nar, ...). Also material names from texture
            names. Recall 82.1% (4,404 named pairs), ~565 cands/texture. 85 hits.
  SLOT      folder of a named unit using the material (+ textures/, materials/) x (unit base, unit-slot name e.g.
            m_weapon, unit_slot) x slot suffixes; material = <dir>/materials/<slot>[_standard]. Recall 73.4% of
            covered. 101 hits.
  ARCHSLOT  slot name x folders of named resources in the material's archives (unit unnamed). Recall 25.8% of
            covered. 19 hits.
  WEAPON    equipment / hellpod / vehicle folders x <folder base>_<part> (part = slot names, a part vocabulary)
            x customisation suffixes (_nac, __array, _strip_array, material _standard).
  FOLDERBASE (inside MAT and SLOT) <asset>_<part>: armor/<set>/textures/<set>_<part>_nac / __array, from material
            armor/<set>/materials/m_<part> or unit slot m_<part>. Found by the armor product search (315 hits), then
            reproduced by gen.
  SPEEDTREE speedtree folder (+/textures) x speedtree-name prefixes (+_billboard/_atlas/_bark/_leaves) x learned slot
            suffixes (tex0 -> _albedo_opacity, tex1 -> _normal, tex2 -> _depth). The context/st product searches found
            ~600 names; this gen rule keeps them coming as speedtrees get names.
  UI2       content/ui folder x learned leading-token prefixes (1-5 tokens) x every path component of every known
            name (objective_<objective folder>, icon_strat_hud_<...>). 30 hits.
  SUBFOLDER material/texture in a folder named after the material: equipment/attachment/<cat>/materials/<B>/[m_]<B>
            [_standard], .../textures/<B>/<B>_nac (B from equipment leaves x part words x qualifiers); textures of any
            known material in textures/<material or unit leaf variant>/ (also env_super_earth, env_ship); known units
            -> materials/<unit>/<unit>. ~330 hits. ~28M candidates, ~25 s.
  DISPLAY   in-game names (loc_name of the folder's entities; 1-4 word runs, snake / fused,
            designations ar23a) [+ _part] as texture / material bases in the asset folder (punisher_slugger_nac,
            bastion_tank_nac, m_heavy_machinegun_standard). context/textures/display_names.json. ~5.7M, ~25 hits.
  WEAPON2   PERM: attachment material/texture folders from permuted subsets
            of an attachment unit's leaf tokens (unit smg_flamer_standard_magazine -> materials/flamer_smg_magazine_
            standard/flamer_smg_magazine_standard; textures/<material subfolder>/<permuted tokens + mag/standard>:
            sniper_rifle_magazine/sniper_rifle_standard_mag_nac, sniper_rifle_duo_magazine_standard/duo_sniper_
            magazine_nac). WPART: attachment/underbarrel/underbarrel_<part>_<weapon>, <weapon>_default_<part>,
            optics/optics_<weapon>_<part> (underbarrel_grenade_launcher_grenadier, assault_rifle_legacy_default_grip,
            optics_assault_rifle_helghast_ironsight). SCREEN: optics/materials/m_optics_<weapon>_screen. CROSSHAIR:
            optics/textures/crosshair_[static_]<w>[_<w>][_NN] (crosshair_static_reddot_dot_01, crosshair_sniper_01),
            art_shared/textures/<shape>_lens_occlusion. SCENE: unnamed unit whose node-2 (scene) thin32 is known x
            every known folder (scene names cracked as thin32 with gputhin's group mode: thin(X) = node 2 confirmed by
            thin(g_X / g_X_LOD1 / g_X_shadow) = another node of the same unit). ~2.2M candidates, ~1 min.
  ENVLUT    unnamed material_lut of a named material: asset folder x textures/[<sub>|<stem>/] x
            stem (m_/_standard/_NN dropped, cy_/se_ added) x _strip/_strip_array/_striparray/_array[_variation]. ~1M.
  MATSTRIP  unnamed material_lut of a named non-armor material: <A>/material_strip[s]/
            [<sub>/]<leaf>, A = material folder minus materials|material (and its subfolder), sub in {core stems,
            standard, <asset>_standard, <asset>}, leaf in {core, m_core, core_standard, core_strip}; core = material
            leaf with/without m_ / _standard, the material subfolder, units using the material, <asset>_<core>.
            Leave-one-out 82% of named non-armor strips, ~900 cands a material. (Armor strips: armor.py.)
  PROPAGATE (S5, a shape from the sibling solve) textures with a word seen in <= 2 named leaves (newlights_nac,
            t_spark_streak_01, chemtrails_01): the word put into the folder's sibling stems, the leaf tried in sibling
            asset folders, number tokens swept 00..12 (materials.propagate_parts). ~0.06M.
  Material folders: a material in <A>/materials/<sub>/ (or the singular /material/) has its textures in <A>/textures,
  <A>/textures/<sub> and <A>/textures/<stem> (and its strips in <A>/material_strips), not in <A>/materials/textures.
  Inputs rebuilt from the index at the start of every gen / big (refresh()): tokens.txt, display_names.json; slot
  names also from context/materials/slot_guesses.tsv and from the thin32 of every known leaf.
Not in the per-round stream (run by name: `gen custlib`, `gen ui2`): CUSTLIB (constant lists, run once) and UI2
(the `uipath` big job covers it, so only new lines are hashed).
Big searches (product mode, `big`): DIRSLOT (every folder x every slot name incl. cracked ones x 22 suffixes, 49 hits
at 618M), LUT (material_lut / part discovery, 64 hits at 489M), TERRAIN (terrain folders x biome prefix x words x
suffixes, 18 hits at 1.45G), UI (prefixes x tokens and token pairs, 23 hits at 412M), CONTEXT (all
context anchors x '' / _token / _NN x slot suffixes; 522 hits at 9.3G on its first run), UIPATH (the UI2 rule:
content/ui prefixes x every known path component, ~190M).
Slot names: `slots > cand.txt` (writes slot_targets.tsv first), then `hashprobe slot_targets.tsv -thin < cand.txt`,
then `slots-accept <hits>` cracks unresolved unit
material-slot thin hashes (185 of 988 on build 26568081) into context/textures/slot_names_cracked.tsv, which
gen / big then use as bases (they are only confirmed when a full 64-bit path hits).
Full `gen`: ~97M candidates a round (274M with UI2 / CUSTLIB in the stream), ~20 s.
"""
import os as _os, sys as _sys  # noqa: E401
_d = _os.path.dirname(_os.path.abspath(__file__))
while not _os.path.isfile(_os.path.join(_d, 'loop', 'paths.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'loop'))
import paths  # noqa: E402
import collections
import gzip
import glob
import itertools
import os
import re
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import (ROOT, WORK, CONTEXT, Emit, load_known, murmur64, type_hash, reslist, resdump, split,  # noqa: E402
                    strip_m, ordered)

# ---- one place for build-specific inputs ----
SNAPSHOT = os.environ.get('STINGRAY_SNAPSHOT', paths.SNAPSHOT)
FILEDIVER_TEXTURE_SLOTS = os.path.join(paths.FILEDIVER_HASHES, 'material_textures.txt')
CTX = os.path.join(CONTEXT, 'textures')
DUMP = os.path.join(CTX, 'dump')
TOKENS = os.path.join(CTX, 'tokens.txt')
SCENES = os.path.join(CTX, 'unit_scene.tsv')
SLOT_GUESSES = os.path.join(CONTEXT, 'materials', 'slot_guesses.tsv')
T_MAT, T_UNIT, T_TEX, T_ST = (type_hash(x) for x in ('material', 'unit', 'texture', 'speedtree'))
GENERIC_SLOTS = {'m_shadow', 'm_collision', 'm_character_shadow', 'lambert1', 'surface', 'm_gibs', 'blinn1',
                 'constant', 'm_collison'}
SUBS = ('textures', 'texture', 'textures_packed', 'texture_packed')
MATDIRS = ('materials', 'material')
STRIPS = ('material_strips', 'material_strip')
FOLDER_WORDS = SUBS + MATDIRS + STRIPS     # last folder segments that are not the asset itself
TERRAIN_SUF = ['_nar', '_albedo_graded', '_albedo', '_displacement', '_nad', '_mask', '_normal', '_nms', '_graded',
               '_nar_lowres', '_albedo_lowres', '_array', '_array_lowres']
DIRSLOT_SUF = ['_nac', '__array', '_array', '_strip', '_strip_array', '_nar', '_albedo', '_normal', '_mra', '_mask',
               '_emissive', '_color', '_cfd', '_ccras', '_sss', '_bci', '_data', '_opacity', '_nad', '_displacement',
               '_albedo_graded', '<empty>']
WEAPON_SUF = ['_nac', '__array', '_array', '_strip_array', '_strip', '_standard']
PLAIN_SUF = ('', '_00', '_01')


def out(s):
    sys.stdout.write(s)


PROD_JOIN = 64   # prod: leading parts are joined only while the joined list stays this short


def prod(E, *parts):
    """E.product with tiny leading parts joined in Python (a folder x ('', 'm_') -> 2 lines), so namehash, which spreads
    a product's FIRST part over its workers, gets a few lines to split. Same candidates in the same order either way.
    Joining stops at PROD_JOIN lines: joining up to 50,000 (as this did) wrote every folder + stem string out in full,
    1.87 GB of gen-batch file a round instead of the parts. Sets and dicts are sorted (ordered)."""
    parts = [p if isinstance(p, list) else list(ordered(p)) for p in parts]
    while len(parts) > 1 and len(parts[0]) * len(parts[1]) <= PROD_JOIN:
        parts[0:2] = [[a + b for a in parts[0] for b in parts[1]]]
    E.product(*parts)


class Lines:
    """Candidates that are not a product, given as newline-terminated blocks; sent to E as one-part products of
    ~100k lines (one E.line call per candidate is slower)."""
    def __init__(self, E, blocks=20000):
        self.E, self.max, self.buf = E, blocks, []

    def __call__(self, s):
        self.buf.append(s)
        if len(self.buf) >= self.max:
            self.flush()

    def flush(self):
        s = ''.join(self.buf)
        self.buf = []
        if s:
            self.E.product(s[:-1].split('\n'))


def tsv(path):
    return [l.rstrip('\n').split('\t') for l in open(path, encoding='utf-8')] if os.path.exists(path) else []


def write_atomic(path, text):
    """Other modules (armor, ui) read tokens.txt while a gen stream may rewrite it: temp file + os.replace."""
    tmp = '%s.%d.tmp' % (path, os.getpid())
    with open(tmp, 'w', encoding='utf-8') as o:
        o.write(text)
    os.replace(tmp, path)


def refresh():
    """Rebuild the inputs that derive from the known names, at the start of every gen / big (written only by
    extract they go stale: 1,078 index tokens such as strips / 5mps / 4ga / 6km were missing from such a tokens.txt)."""
    tokens()
    extract_display()


# ------------------------------------------------------------------------------------------------ extract
def extract():
    os.makedirs(CTX, exist_ok=True)
    res = {}   # hash -> (type, [archives])
    with gzip.open(os.path.join(SNAPSHOT, 'resources.tsv.gz'), 'rt', encoding='utf-8') as f:
        next(f)
        for l in f:
            p = l.rstrip('\n').split('\t')
            if p[0] in (T_MAT, T_UNIT, T_TEX, T_ST):
                res.setdefault((p[0], p[1]), p[8].split(',') if p[8] not in ('', '-') else [])
    with open(os.path.join(CTX, 'resources.tsv'), 'w', encoding='utf-8') as o:
        for (t, h), a in sorted(res.items()):
            o.write('%s\t%s\t%s\n' % ({T_MAT: 'material', T_UNIT: 'unit', T_TEX: 'texture', T_ST: 'speedtree'}[t], h,
                                      ','.join(a)))
    items = {t: [h for (tt, h) in res if tt == t] for t in (T_MAT, T_UNIT, T_ST)}
    for t, hs in items.items():
        resdump([(h, t) for h in hs], os.path.join(DUMP, t))
    mats = {int(h, 16) for h in items[T_MAT]}
    texs = {int(h, 16) for (t, h) in res if t == T_TEX}
    # material -> texture slots
    with open(os.path.join(CTX, 'mat_tex.tsv'), 'w') as o:
        for fpath in glob.glob(os.path.join(DUMP, T_MAT, '*')):
            mh = os.path.basename(fpath).split('.')[0]
            b = open(fpath, 'rb').read()
            if len(b) < 0x88:
                continue
            nt = struct.unpack_from('<I', b, 0x40)[0]
            if nt > 64 or 0x88 + 12 * nt > len(b):
                continue
            keys = struct.unpack_from('<%dI' % nt, b, 0x88)
            vals = struct.unpack_from('<%dQ' % nt, b, 0x88 + 4 * nt)
            for k, v in zip(keys, vals):
                o.write('%s\t%08x\t%016x\n' % (mh, k, v))
    # unit -> material slots, unit -> textures
    with open(os.path.join(CTX, 'unit_slots.tsv'), 'w') as o1, open(os.path.join(CTX, 'unit_tex.tsv'), 'w') as o2:
        for fpath in glob.glob(os.path.join(DUMP, T_UNIT, '*')):
            uh = os.path.basename(fpath).split('.')[0]
            b = open(fpath, 'rb').read()
            done = False
            for off in range(0, len(b) - 12, 4):
                v = struct.unpack_from('<Q', b, off)[0]
                if v in texs:
                    o2.write('%s\t%016x\t%d\n' % (uh, v, off))
                if done:
                    continue
                c = struct.unpack_from('<I', b, off)[0]
                if 1 <= c <= 64 and off + 4 + 12 * c <= len(b):
                    vals = struct.unpack_from('<%dQ' % c, b, off + 4 + 4 * c)
                    if all(x in mats for x in vals):
                        keys = struct.unpack_from('<%dI' % c, b, off + 4)
                        for k, x in zip(keys, vals):
                            o1.write('%s\t%08x\t%016x\n' % (uh, k, x))
                        done = True
    # speedtree -> materials
    with open(os.path.join(CTX, 'st_refs.tsv'), 'w') as o:
        for fpath in glob.glob(os.path.join(DUMP, T_ST, '*')):
            sh = os.path.basename(fpath).split('.')[0]
            b = open(fpath, 'rb').read()
            seen = set()
            for off in range(0, len(b) - 7, 4):
                v = struct.unpack_from('<Q', b, off)[0]
                if v in mats and v not in seen:
                    seen.add(v)
                    o.write('%s\t%016x\n' % (sh, v))
    unit_scene_keys(rebuild=True)
    tokens()
    extract_display()
    print('context written to', CTX)


def extract_display():
    """display_names.json: asset folder -> in-game names (English EncyclopediaEntry.loc_name* of the entities in the
    folder)."""
    import json
    sys.path.insert(0, paths.LOOP)
    try:
        import datalib_records as ds
        from pathlib import Path
        S = ds.load_strings(Path(SNAPSHOT))
    except Exception as e:  # noqa: BLE001
        print('display names: no strings (%s)' % e)
        S = {}
    n64, _ = load_known()
    D = collections.defaultdict(set)
    for f in glob.glob(os.path.join(paths.RECORD_CACHE, os.path.basename(
            os.path.dirname(SNAPSHOT)).replace('build-', '') + '.*.json.gz')):
        for e, r in json.load(gzip.open(f, 'rt')).items():
            nm = n64.get(e.split(':')[-1].replace('0x', ''))
            if not nm or not nm.startswith('content/'):
                continue
            for k in ('EncyclopediaEntry.loc_name', 'EncyclopediaEntry.loc_name_short',
                      'EncyclopediaEntry.loc_name_upper', 'EncyclopediaEntry.loc_name_short_upper'):
                v = r.get(k)
                if isinstance(v, (int, float)) and int(v) in S:
                    D[nm.rsplit('/', 1)[0]].add(S[int(v)])
    write_atomic(os.path.join(CTX, 'display_names.json'), json.dumps({k: sorted(v) for k, v in sorted(D.items())},
                                                                      indent=0))


def tokens():
    """Vocabulary: tokens of every known name, most frequent first (ties by word, so the order is stable and the big
    jobs' part files only change where the index did)."""
    n64, n32 = load_known()
    c = collections.Counter()
    for n in list(n64.values()) + list(n32.values()):
        for t in re.split(r'[^a-z0-9]+', n.lower()):
            if t and len(t) <= 24:
                c[t] += 1
    write_atomic(TOKENS, ''.join(t + '\n' for t, _ in sorted(c.items(), key=lambda kv: (-kv[1], kv[0]))))


# ------------------------------------------------------------------------------------------------ context model
class Ctx:
    def __init__(self):
        self.n64, self.n32 = load_known()
        for w in open(FILEDIVER_TEXTURE_SLOTS, encoding='utf-8') if os.path.exists(FILEDIVER_TEXTURE_SLOTS) else []:
            w = w.strip()
            if w and not w.startswith('//'):
                self.n32.setdefault('%08x' % (murmur64(w) >> 32), w)
        cracked = os.path.join(CTX, 'slot_names_cracked.tsv')
        for p in tsv(cracked):
            self.n32.setdefault(p[0], p[1])
        self.resolve_slots()
        self.res = {(p[0], p[1]): p[2].split(',') if p[2] else [] for p in tsv(os.path.join(CTX, 'resources.tsv'))}
        self.arch = {}
        for (t, h), a in self.res.items():
            self.arch.setdefault(h, a)
        self.unnamed = {(t, h) for (t, h) in self.res if h not in self.n64}
        self.M = collections.defaultdict(list)          # mat -> [(slot name, tex hash)]
        for m, k, v in tsv(os.path.join(CTX, 'mat_tex.tsv')):
            self.M[m].append((self.n32.get(k, k), v))
        self.use = collections.Counter(v for rs in self.M.values() for _, v in rs)
        self.slots = collections.defaultdict(list)      # mat -> [(unit hash, slot name)]
        for u, k, m in tsv(os.path.join(CTX, 'unit_slots.tsv')):
            self.slots[m].append((u, self.n32.get(k)))
        self.unit_tex = tsv(os.path.join(CTX, 'unit_tex.tsv'))
        self.learn()

    def resolve_slots(self):
        """Unit / material slot thin keys that slot_names_cracked.tsv lacks: the materials module's
        slot_guesses.tsv (32 more unit slots) and the thin32 of every known leaf, [m_]<leaf> (slots are mostly named
        after their material: m_rock_blend_01, m_grenade_75mm; 107 more). Hash-checked, rebuilt every run."""
        keys = {p[1] for p in tsv(os.path.join(CTX, 'unit_slots.tsv')) if len(p) > 2}
        keys |= {p[1] for p in tsv(os.path.join(CTX, 'mat_tex.tsv')) if len(p) > 2}
        want = keys - set(self.n32)
        for p in tsv(SLOT_GUESSES):
            if len(p) > 1 and p[0] in want and '%08x' % (murmur64(p[1]) >> 32) == p[0]:
                self.n32[p[0]] = p[1]
                want.discard(p[0])
        W = set()
        for n in self.n64.values():
            b = strip_m(n.rsplit('/', 1)[-1].lower())
            W |= {b, 'm_' + b}
        for w in W:
            k = '%08x' % (murmur64(w) >> 32)
            if k in want:
                self.n32[k] = w
                want.discard(k)

    def name(self, h):
        return self.n64.get(h, '')

    def own(self, tex):
        n = self.name(tex)
        return n and self.use[tex] < 20 and not n.startswith('content/art_shared') and '/' in n

    def learn(self):
        """slot -> generic suffixes, from named textures in named slots."""
        S = collections.defaultdict(collections.Counter)
        last = collections.Counter()
        for rs in self.M.values():
            for s, v in rs:
                n = self.name(v)
                if n:
                    last[n.rsplit('_', 1)[-1]] += 1
                if not self.own(v):
                    continue
                for stem, tail in tails(split(n)[1]):
                    S[s][tail] += 1

        def generic(t):
            # frequent tokens; a digit token only as the last one and not as plain numbering (_nac_01 and ___0123
            # are suffixes, _01 / _2 are not: '', _00, _01 are added in emit_material)
            ts = [x for x in t.split('_')[1:] if x]
            if not ts or not all(last[x] >= 5 for x in ts) or any(x.isdigit() for x in ts[:-1]):
                return False
            return not (ts[-1].isdigit() and (len(ts) == 1 and len(ts[-1]) <= 2))
        G = collections.Counter()
        for c in S.values():
            G.update(c)
        self.glob = [t for t, c in G.most_common(200) if generic(t) and not t[-1].isdigit()][:30]
        self.suf = {}
        for s, c in S.items():
            v = [t for t, n in c.most_common() if n >= 2 and generic(t)]
            plain = [t for t in v if not t[-1].isdigit()][:12]
            dig = [t for t in v if t[-1].isdigit()][:4]     # _data_01, ___0123: on top of the plain list
            self.suf[s] = (plain if len(plain) >= 2 else list(dict.fromkeys(plain + self.glob))) + dig

    def suffixes(self, slot):
        return self.suf.get(slot) or self.glob


def tails(base, maxtok=3):
    """(stem, tail) cuts at the last maxtok underscores (a run of underscores is walked one by one, so x___0123 also
    gives ___0123)."""
    o, i = [], len(base)
    for _ in range(maxtok):
        i = base.rfind('_', 0, i)
        if i <= 0:
            break
        o.append((base[:i], base[i:]))
        if base[i - 1] == '_':
            o.append((base[:i - 1], base[i - 1:]))
    return o


def asset_of(d):
    """(A, sub) for a material folder <A>/materials|material[/<sub>]; (d, '') for any other folder."""
    segs = d.split('/')
    for i in range(len(segs) - 1, 0, -1):
        if segs[i] in MATDIRS:
            return '/'.join(segs[:i]), '/'.join(segs[i + 1:])
    return d, ''


def folders_from_dir(d):
    """Texture folders for a material (or unit) folder d. A material in <A>/materials/<sub>/ keeps its textures in
    <A>/textures and <A>/textures/<sub> (803 named), never in <A>/materials/textures (1 named)."""
    par, _, last = d.rpartition('/')
    o = {d, par}
    for x in SUBS:
        o.add(par + '/' + x)
        if last not in MATDIRS or x == 'textures':
            o.add(d + '/' + x)
    o.add(par + '/materials')
    A, sub = asset_of(d)
    if sub:
        o |= {A, A + '/textures/' + sub} | {A + '/' + x for x in SUBS}
    o.add(A + '/material_strips')
    return {x for x in o if x}


def mat_folders(F):
    """Material folders for texture / unit folders: <X>/textures[/<sub>] -> <X>/materials|material[/<sub>] and <X>;
    other folders as they are. (Using texture folders as material folders rebuilt 2.4% of named materials leave-one-
    out, this mapping 40%.)"""
    o = set()
    for d in F:
        segs = d.split('/')
        for k in (1, 2):
            if len(segs) > k and segs[-k] in SUBS + STRIPS:
                base, rest = segs[:-k], segs[len(segs) - k + 1:]
                for m in MATDIRS:
                    o.add('/'.join(base + [m] + rest))
                    o.add('/'.join(base + [m]))
                o.add('/'.join(base))
                break
        else:
            o.add(d)
    return {x for x in o if x}


STEM_PREFIXES = ('se_', 'cy_', 'il_', 'bug_', 'bot_', 'hd_', 'cyb_', 'ill_', 'cha_', 'npc_', 'prop_', 'env_')
FACTION_WORDS = ('cyborg', 'cyborgs', 'illuminate', 'bug', 'bugs', 'se', 'cy', 'il', 'helldiver', 'helldivers', 'seaf')


def base_variants(n, deep=True):
    o = {n}
    t = n.split('_')
    if t[0] == 'm' and len(t) > 1:
        t = t[1:]
        o.add('_'.join(t))
    if deep:
        for i in range(len(t)):
            if len(t) > 1:
                o.add('_'.join(t[:i] + t[i + 1:]))
        for k in (1, 2, 3):
            if len(t) > k:
                o.add('_'.join(t[:-k]))
                o.add('_'.join(t[k:]))
        # faction / area prefix the material name does not carry (se_eagle_body_nac for
        # m_eagle_body, cy_chemical_backpack_nar for cyborg_chemicals_backpack), on the stem and on the stem with a
        # leading faction word dropped and plural tokens made singular
        core = {'_'.join(t)}
        if len(t) > 1 and t[0] in FACTION_WORDS:
            core.add('_'.join(t[1:]))
        for x in list(core):
            u = x.split('_')
            core.add('_'.join(w[:-1] if len(w) > 3 and w.endswith('s') else w for w in u))
        o |= {p + x for p in STEM_PREFIXES for x in core if x and not x.startswith(p)}
    return {b for b in o if b}


def sources_mat(c, m):
    F, B = set(), set()
    mn = c.name(m)
    if '/' in mn:
        d, b = split(mn)
        F |= folders_from_dir(d)
        B |= base_variants(b)
        A, sub = asset_of(d)
        asset = split(d)[1] if split(d)[1] not in ('materials', 'material', 'textures') else split(split(d)[0])[1]
        B.add(asset + '_' + strip_m(b))          # FOLDERBASE: armor/<set>/textures/<set>_<part>_nac
        if A != d:
            B.add(split(A)[1] + '_' + strip_m(b))
        if sub:   # <A>/materials/<sub>/m_x -> <A>/textures/<stem>/<stem>_nac, stem from the material, sub or units
            S = {re.sub(r'_standard$', '', x) for x in base_variants(b, deep=False) | {sub}}
            for u, _ in c.slots.get(m, []):
                if '/' in c.name(u):
                    S |= base_variants(split(c.name(u))[1], deep=False)
            B |= S
            F |= {A + '/textures/' + x for x in S if x}
    for s, v in c.M[m]:
        if c.own(v):
            d, b = split(c.name(v))
            F.add(d)
            for stem, _ in tails(b):
                B |= base_variants(stem, deep=False)
    return F, B


def sources_slot(c, m):
    F, B = set(), set()
    for u, sl in c.slots.get(m, []):
        un = c.name(u)
        if '/' not in un:
            continue
        d, ub = split(un)
        F |= folders_from_dir(d) | {d + '/textures', d + '/materials'}
        B |= base_variants(ub)
        if sl and sl not in GENERIC_SLOTS and len(sl) < 60:
            s = sl.lower()
            B |= base_variants(s)
            B.add(ub + '_' + strip_m(s))
            asset = split(d)[1]
            B.add(asset + '_' + strip_m(s))      # FOLDERBASE
    return F, B


def arch_folders(c):
    AF = collections.defaultdict(set)
    for (t, h), a in c.res.items():
        n = c.name(h)
        if '/' in n:
            for x in a:
                AF[x].add(split(n)[0])
    return AF


def sources_arch(c, m, AF, maxf=180):
    B = set()
    for u, sl in c.slots.get(m, []):
        if sl and sl not in GENERIC_SLOTS and len(sl) < 60:
            B |= base_variants(sl.lower(), deep=False)
    if not B:
        return set(), set()
    F = set()
    a = c.arch.get(m, [])
    if len(a) > 6:
        return set(), set()
    for x in a:
        for d in AF.get(x, ()):
            par, _, last = d.rpartition('/')
            F.add(d)
            if last in ('textures', 'materials', 'material', 'texture') + STRIPS:
                F |= {par, par + '/textures', par + '/materials'}
            else:
                F |= {d + '/textures', d + '/materials'}
    return (F, B) if len(F) <= maxf else (set(), set())


def emit_material(c, m, F, B, E):
    """texture candidates for the unnamed slots of m, and material names if m is unnamed"""
    tgt = [s for s, v in c.M[m] if not c.name(v)]
    named_m = bool(c.name(m))
    if not F or (not tgt and named_m):
        return
    sufs = set()
    for s in tgt:
        sufs.update(c.suffixes(s))
    if tgt:   # learn() cannot learn these: texture leaf = material stem (+167 of 706 misses), _00 / _01 (+19)
        sufs.update(PLAIN_SUF)
    sl = sorted(sufs)
    fl, bl = [f + '/' for f in sorted(F)], sorted(B)
    if sl:
        prod(E, fl, bl, sl)
    if not named_m:
        prod(E, [f + '/' + x for f in sorted(mat_folders(F)) for x in ('', 'm_')], bl, ('', '_standard'))


# ------------------------------------------------------------------------------------------------ gen rules
def gen_mat0(c, E):
    units = {u for u, v, off in c.unit_tex}
    for u in sorted(units):
        n = c.name(u)
        if n:
            E.line(n + '_mat0')
            E.line(n + '_hmap')
    for (t, h) in c.res:   # units only (texture names here would make 7k *_mat0_mat0 junk)
        n = c.name(h)
        if t == 'unit' and '/terrain_units/' in n and h not in units:
            E.line(n + '_mat0')
            E.line(n + '_hmap')


def gen_mat(c, E):
    for m in list(c.M):
        F, B = sources_mat(c, m)
        emit_material(c, m, F, B, E)


def gen_slot(c, E):
    for m in list(c.M):
        F, B = sources_slot(c, m)
        emit_material(c, m, F, B, E)


def gen_archslot(c, E):
    AF = arch_folders(c)
    for m in list(c.M):
        F, B = sources_arch(c, m, AF)
        emit_material(c, m, F, B, E)


def slot_vocab(c):
    S = set()
    for rs in c.slots.values():
        for u, s in rs:
            if s and s not in GENERIC_SLOTS and len(s) < 50 and ' ' not in s:
                s = s.lower()
                S.add(s)
                S.add(strip_m(s))
    return S


def gen_weapon(c, E):
    parts = {strip_m(s) for s in slot_vocab(c)} | set(
        'weapon scope muzzle magazine mag barrel stock body grip optics sight handle trigger blade launcher rocket '
        'projectile shell casing ammo clip drum belt bolt rail laser lens screen light lights emissive canister tank '
        'base top bottom front back left right attachment attachments details detail kit frame'.split())
    dirs = set()
    for n in c.n64.values():
        if n.startswith('content/fac_') and ('/equipment/' in n or '/hellpod/' in n or '/vehicles/' in n):
            d = split(n)[0]
            if split(d)[1] in ('textures', 'materials', 'material', 'texture', 'animations', 'animation'):
                d = split(d)[0]
            dirs.add(d)
    pl = sorted(parts)
    # three products, the <folder>/<kind>/<base>_ heads of every folder as the first part (the same part and suffix
    # lists followed each folder's own products: 3,906 copies of the part list, 6.3M lines a round)
    heads = ([], [], [])
    for d in sorted(dirs):
        db = split(d)[1]
        bases = [b + '_' for b in sorted(base_variants(db, deep=False) | {db})]
        for h, k in zip(heads, ('/textures/', '/materials/', '/materials/m_')):
            h += [d + k + b for b in bases]
    E.product(heads[0], pl, ['_nac', '__array', '_array', '_strip_array'])
    E.product(heads[1], pl, ['_standard', ''])
    E.product(heads[2], pl)


def ui_prefixes(c, depth=6):
    FP = collections.defaultdict(set)
    for (t, h) in c.res:
        n = c.name(h)
        if t != 'texture' or not n.startswith('content/ui/'):
            continue
        d, b = split(n)
        tk = b.split('_')
        FP[d].add('')
        for k in range(1, min(depth, len(tk))):
            FP[d].add('_'.join(tk[:k]) + '_')
    return sorted(d + '/' + p for d, ps in FP.items() for p in ps)


def path_components(c):
    B = set()
    for n in c.n64.values():
        if '/' not in n:
            continue
        for x in n.lower().split('/')[1:]:
            if 2 < len(x) < 50:
                B.add(x)
                for pre in ('m_', 'cha_', 'obj_', 'fac_', 'env_', 'gen_', 'planet_', 'icon_'):
                    if x.startswith(pre):
                        B.add(x[len(pre):])
    return sorted(B)


def gen_ui2(c, E):
    E.product(ui_prefixes(c), path_components(c))


def gen_speedtree(c, E):
    """speedtree folder (+/textures) x speedtree-name prefixes (+_billboard/_atlas/_bark) x learned slot suffixes"""
    st = collections.defaultdict(list)
    for p in tsv(os.path.join(CTX, 'st_refs.tsv')):
        st[p[1]].append(p[0])
    for m, sts in st.items():
        tgt = [s for s, v in c.M[m] if not c.name(v) and c.use[v] < 20]
        if not tgt:
            continue
        sufs = sorted({x for s in tgt for x in c.suffixes(s)})
        F, B = set(), set()
        for s, v in c.M[m]:
            n = c.name(v)
            if c.own(v):
                d, b = split(n)
                F.add(d)
                for stem, _ in tails(b):
                    B.add(stem)
        for h in sts:
            n = c.name(h)
            if '/' not in n:
                continue
            d, b = split(n)
            F |= {d, d + '/textures'}
            t = b.split('_')
            for k in range(1, len(t) + 1):
                x = '_'.join(t[:k])
                B |= {x, x + '_billboard', x + '_atlas', x + '_bark', x + '_leaves'}
        prod(E, [f + '/' for f in sorted(F)], B, sufs)


SUB_PARTS = ('magazine mag drum box canister cannister battery heatsink cell clip belt scope sight optics optic muzzle '
             'grenade missile rocket shell shells ammo stock grip barrel launcher bayonet flashlight laser light '
             'foregrip verticalgrip choke compensator suppressor flashhider muzzlebreak attachment attachments '
             'cartridge round rounds bullet bullets projectile dart bolt arrow harpoon tank fuel hose screen lens '
             'reticle rail mount handle strap pack backpack weapon kit').split()
SUB_QUALS = ['', '_standard', '_extended', '_large', '_small', '_medium', '_drum', '_short', '_long', '_01', '_02',
             '_fastreload', '_box', '_heavy']
SUB_ABBR = [('magazine', 'mag'), ('personal_defense_weapon', 'pdw'), ('combat_walker', 'cw'), ('assault_rifle', 'ar'),
            ('_pistol', ''), ('_rifle', ''), ('_launcher', '')]


def sub_variants(b):
    v = {b, strip_m(b)}
    for x in list(v):
        for s in ('_standard', '_std', '_01'):
            if x.endswith(s):
                v.add(x[:-len(s)])
    for x in list(v):
        for a, r in SUB_ABBR:
            if a in x:
                v.add(x.replace(a, r, 1).strip('_'))
    return {x for x in v if x}


def gen_subfolder(c, Em):
    """SUBFOLDER: attachment materials and textures sit in a folder named after the material:
    equipment/attachment/<cat>/materials/<B>/[m_]<B>[_standard] and .../textures/<B>/<B>_nac / __array (B = material
    leaf without m_, sometimes with _standard: materials/volley_gun_magazine_standard/m_volley_gun_magazine_standard
    -> textures/volley_gun_magazine_standard/volley_gun_magazine_nac). Texture stems also shorten words
    (assault_rifle_karbin_mag_nac, railgun_mag_nac, revolver_cartridge_nac, pdw_pepper_nac, ironsight_nac) or use the
    unit slot name (marksman_rifle_drake_magazine/m_magazine_nac). Same layout also seen in backpacks
    (minigun_backpack/textures/minigun_magazine/minigun_magazine_nac). ~290 hits on build 26568081."""
    EQ = 'content/fac_helldivers/equipment/'
    L = set()
    for n in c.n64.values():
        if n.startswith(EQ) or n.startswith('content/fac_helldivers/hellpod/') or n.startswith(
                'content/fac_helldivers/vehicles/'):
            p = n.split('/')
            if len(p) >= 5:
                L.add(p[4])
            if len(p) == 6 and '/attachment/' in n:
                t = p[5].split('_')
                for i in range(1, len(t) + 1):
                    L.add('_'.join(t[:i]))
    for l in list(L):
        t = l.split('_')
        if len(t) >= 2:
            L.add(t[0] + t[1] + ('_' + '_'.join(t[2:]) if len(t) > 2 else ''))
        for i in range(1, len(t)):
            L.add('_'.join(t[:i]))
    L -= {'materials', 'textures', 'animation', 'animations', ''}
    B = set(L)
    for l in L:
        for p in SUB_PARTS:
            for q in SUB_QUALS:
                B.add(l + '_' + p + q)
    # ~2M leaves (most of this rule's ~39M lines): the leaf repeats in its folder and name (<b>/<b>: no product of
    # parts holds that), so per chunk of 20k leaves: 4 category folders x /materials/ x (<b>/<b>, <b>/m_<b>) x
    # ('', _standard), and x /textures/ x <b>/<b> x _nac. The pairs are written once per form, the suffixes and
    # kind folders as parts (0.87 GB a round when every tail was written out in full)
    ds = [EQ + 'attachment/' + cat for cat in ('magazine', 'muzzle', 'optics', 'underbarrel')]
    bl = sorted(B)
    for i in range(0, len(bl), 20000):
        ch = bl[i:i + 20000]
        Em.product([d + '/materials/' for d in ds], [x for b in ch for x in (b + '/' + b, b + '/m_' + b)],
                   ['', '_standard'])
        Em.product([d + '/textures/' for d in ds], [b + '/' + b for b in ch], ['_nac'])
    lines = Lines(Em)
    # known units: <dir>/materials/<unit>/[m_]<unit>[_standard], <dir>/textures/<unit>/<unit>_nac (env_ship hits)
    for (t, h) in c.res:
        if t != 'unit' or h not in c.n64:
            continue
        d, _, u = c.n64[h].rpartition('/')
        vs = {u}
        tt = u.split('_')
        if tt[-1].isdigit():
            vs.add('_'.join(tt[:-1]))
        for v in sorted(vs):
            for x in sorted(vs):
                lines('%s/materials/%s/%s\n%s/materials/%s/m_%s\n%s/materials/%s/%s_standard\n'
                      '%s/materials/%s/m_%s_standard\n%s/textures/%s/%s_nac\n%s/textures/%s/%s__array\n' % (
                          d, v, x, d, v, x, d, v, x, d, v, x, d, v, x, d, v, x))
    lines.flush()
    # textures of known materials: <asset>/textures/<B or variant>/<variant>_nac|__array
    for m in sorted(set(c.n64.values())):
        if not m.startswith('content/'):
            continue
        mm = re.search(r'/materials?/', m)    # also the singular /material/ layout
        if not mm:
            continue
        base, rest = m[:mm.start()], m[mm.end():].split('/')
        v = sub_variants(rest[-1]) | {split(base)[1]}
        if len(rest) > 1:
            v |= sub_variants(rest[0])
        slots = {s for _, s in c.slots.get(murmur64_hex(m), []) if s}
        v |= slots | {strip_m(s) for s in slots}
        prod(Em, [base + '/textures/' + (F + '/' if F else '') for F in sorted(v | {''})], v, ('_nac', '__array', '_array'))


DISPLAY_PARTS = [''] + ['_' + p for p in (
    'weapon magazine mag drum box canister battery heatsink scope sight optics muzzle grenade missile rocket ammo '
    'stock grip barrel launcher attachments kit body screen lens backpack pack shell cartridge projectile '
    'standard').split()]


def display_variants(s):
    s = s.lower().replace('&', ' ').replace("'", '').replace('’', '')
    out, w = set(), []
    for t in re.findall(r'[a-z0-9]+(?:-[a-z0-9]+)*', s):
        if '-' in t:     # designation: AR-23A -> ar23a, ar_23a, ar23, ar_23
            out |= {t.replace('-', ''), t.replace('-', '_')}
            m = re.match(r'([a-z]+)-?(\d+)([a-z]*)$', t)
            if m:
                out |= {m.group(1) + m.group(2), m.group(1) + '_' + m.group(2)}
        else:
            w.append(t)
    for i in range(len(w)):
        for j in range(i + 1, min(len(w), i + 4) + 1):
            out |= {'_'.join(w[i:j]), ''.join(w[i:j])}
    return {x for x in out if len(x) > 1}


def gen_display(c, E):
    """DISPLAY: in-game names as texture / material bases in the asset's own folder:
    pump_shotgun_slug/textures/punisher_slugger_nac, vehicles/tank/textures/bastion_tank_nac,
    heavy_mg/materials/m_heavy_machinegun_standard, machinegun/materials/machine_gun_standard,
    cha_lieutenant/textures/hulk_body_nac. Names from context/textures/display_names.json (extract). ~5.6M, ~25 hits."""
    import json
    fn = os.path.join(CTX, 'display_names.json')
    if not os.path.exists(fn):
        return
    lines = Lines(E)
    for dd, labs in json.load(open(fn)).items():
        V = set()
        for l in labs:
            V |= display_variants(l)
        leaf = split(dd)[1]
        V |= {leaf.split('_')[0] + '_' + v for v in V} | {leaf + '_' + v for v in V}
        V = list(V)
        prod(E, [dd + '/textures/'], V, DISPLAY_PARTS, ('_nac', '__array', '_array', '_albedo', '_normal', '_mra', '_nar'))
        prod(E, [dd + '/materials/', dd + '/materials/m_'], V, DISPLAY_PARTS, ('', '_standard'))
        prod(E, [dd + '/'], V, DISPLAY_PARTS)
        for v in V:   # the base repeats in folder and name: not a product
            for p in DISPLAY_PARTS:
                b = v + p
                lines('%s/textures/%s/%s_nac\n%s/materials/%s/%s\n%s/materials/%s/m_%s_standard\n' % (
                    dd, b, b, dd, b, b, dd, b, b))
    lines.flush()


CUST_COLOURS = ('black white grey gray red green blue yellow orange brown beige tan olive khaki purple pink gold '
                'silver bronze copper cyan teal navy maroon crimson dark light pale medium default standard camo '
                'desert forest jungle urban arctic snow winter helldiver nacho test base chief truth future mech '
                'siege trench chemical fire racing tactical militarum helghan sharp ivory iron').split()


def gen_customization(c, E):
    """CUSTLIB: the shared customisation library under content/art_shared/textures/customization/:
    pattern_library/mat_lut_pattern_<colour words>[_NN] (pattern_lut slot of armor kits: mat_lut_pattern_black,
    _helldiver_red_01, _gray_light, _nacho_red, _test_00), camo_library/mat_lut_camo_NNN, decal_library/
    <faction>_decal[s][_N|_NN] (decal_sheet: helldiver_decals_00, bot_decals, bot_decals_2, super_earth_decal_00),
    material_library/<x>_library/customization_<x>_tiler_array. ~1M candidates."""
    B = 'content/art_shared/textures/customization/'
    W = CUST_COLOURS
    nums = [''] + ['_%02d' % i for i in range(20)] + ['_%d' % i for i in range(20)] + ['_%03d' % i for i in range(20)]
    words = set(W) | {a + '_' + b for a in W for b in W}
    words |= {'helldiver_' + a + '_' + b for a in W for b in ('light', 'dark', 'medium', 'pale')}
    prod(E, [B + 'pattern_library/mat_lut_pattern_', B + 'camo_library/mat_lut_camo_'], words, nums)
    E.lines('%scamo_library/mat_lut_camo_%03d' % (B, i) for i in range(1000))
    fac = ('helldiver helldivers bot bots automaton cyborg cyborgs bug bugs terminid terminids illuminate squid '
           'super_earth seaf se human vehicle weapon cape emblem warbond hazard number numbers text generic').split()
    # hd_<theme>_decals_00 (hd_weapon / hd_stratagems / hd_environment; source psd hd_decals_00)
    theme = ('environment environments env weapon weapons stratagem stratagems vehicle vehicles armor armour cape '
             'capes helmet emblem emblems hellpod exosuit mech prop props objective objectives ship equipment '
             'backpack warbond flag seaf killzone helghast').split()
    fac = fac + [p + t for p in ('hd_', 'se_', 'bot_', 'helldiver_') for t in theme]
    prod(E, [B + 'decal_library/' + f for f in fac], ('_decals', '_decal', '_decal_sheet'), nums)
    for x in ('composite', 'weathering', 'dirt', 'splatter', 'blood', 'bug', 'detail', 'special', 'grime', 'wear'):
        for lib in ('material_library/%s_library/' % x, 'material_library/%s_tilers/' % x, '%s_library/' % x):
            E.lines(('%s%scustomization_%s_tiler_array' % (B, lib, x), '%s%scustomization_%s_tiler' % (B, lib, x)))


W2_CATS = ('primary_weapons', 'sidearm_weapons', 'support_weapons', 'melee_weapons', 'throwables', 'backpacks')
W2_PARTS = ('ironsight', 'grip', 'scope', 'sight', 'grenade_launcher', 'flamethrower', 'shotgun', 'bayonet', 'muzzle',
            'stock', 'foregrip', 'launcher', 'magazine', 'reddot', 'laser', 'flashlight', 'choke', 'pump', 'barrel')


def unit_scene_keys(rebuild=False):
    """{unit hash: node-2 (scene) thin32 key} from the unit dumps (unit node list after 4127184a). Cached in
    context/textures/unit_scene.tsv: the dumps only change at extract, and reading all 8,019 of them takes ~40 s a round."""
    if not rebuild and os.path.exists(SCENES):
        return {p[0]: p[1] for p in tsv(SCENES) if len(p) > 1}
    out = {}
    for f in glob.glob(os.path.join(DUMP, T_UNIT, '*')):
        b = open(f, 'rb').read()
        o = b.find(b'\x41\x27\x18\x4a')
        if o < 0 or o + 12 > len(b):
            continue
        out[os.path.basename(f).split('.')[0]] = '%08x' % struct.unpack_from('<I', b, o + 8)[0]
    write_atomic(SCENES, ''.join('%s\t%s\n' % kv for kv in sorted(out.items())))
    return out


def _unit_scenes(c):
    """{unit hash: node-2 name} for units whose scene (Maya file) thin hash is known."""
    return {u: c.n32[k] for u, k in unit_scene_keys().items() if k in c.n32}


def gen_weapon2(c, Em):
    """WEAPON2: PERM attachment folders from permuted unit-leaf tokens, WPART
    weapon-specific attachments, CROSSHAIR optics textures, SCREEN scope screens, SCENE unit scene names in folders."""
    E = 'content/fac_helldivers/equipment/'
    names = [n for n in c.n64.values() if n.startswith('content/')]
    att, weapons, matsub = set(), set(), set()
    for n in names:
        p = n.split('/')
        if n.startswith(E + 'attachment/') and len(p) == 6:
            att.add((p[4], p[5]))
        if n.startswith(E + 'attachment/') and len(p) == 8 and p[5] == 'materials':
            matsub.add((p[4], p[6]))
        if n.startswith(E) and len(p) >= 6 and p[3] in W2_CATS:
            weapons.add((p[3], p[4]))
    lines = Lines(Em)
    # PERM: flamer_smg_magazine_standard (unit smg_flamer_standard_magazine), crossbow_magazine_explosive
    for cat, leaf in sorted(att):
        if cat in ('animation', 'textures', 'materials'):
            continue
        A = E + 'attachment/' + cat
        t = leaf.split('_')[:5]
        bs = set()
        for k in range(2, len(t) + 1):
            for comb in itertools.permutations(t, k):
                bs.add('_'.join(comb))
        for b in sorted(bs):   # the stem repeats in folder and name: not a product
            lines('%s/materials/%s/%s\n%s/materials/%s/m_%s_standard\n%s/materials/%s/%s_standard\n'
                  '%s/materials/m_%s_standard\n%s/materials/%s_standard\n%s/textures/%s/%s_nac\n'
                  '%s/textures/%s/%s__array\n%s/textures/%s_nac\n' % (
                      A, b, b, A, b, b, A, b, b, A, b, A, b, A, b, b, A, b, b, A, b))
    # textures/<material subfolder>/<permuted tokens>: sniper_rifle_magazine/sniper_rifle_standard_mag_nac
    for cat, sub in sorted(matsub):
        t = list(dict.fromkeys(sub.split('_') + ['mag', 'standard']))[:6]
        bs = ['_'.join(comb) for k in range(2, len(t) + 1) for comb in itertools.permutations(t, k)]
        prod(Em, ['%sattachment/%s/textures/%s/' % (E, cat, sub)], bs, ('_nac', '__array'))
    # WPART / SCREEN: underbarrel_grenade_launcher_grenadier, underbarrel_flamethrower_smg_flamer,
    # assault_rifle_legacy_default_grip, optics_assault_rifle_helghast_ironsight, m_optics_smart_pistol_screen
    for cat, w in sorted(weapons):
        for p in W2_PARTS:
            lines('%sattachment/underbarrel/underbarrel_%s_%s\n%sattachment/underbarrel/%s_default_%s\n'
                  '%sattachment/optics/optics_%s_%s\n%sattachment/muzzle/muzzle_%s_%s\n%s%s/%s/%s_default_%s\n' % (
                      E, p, w, E, w, p, E, w, p, E, w, p, E, cat, w, w, p))
        lines('%sattachment/optics/materials/m_optics_%s_screen\n%sattachment/optics/optics_%s\n' % (E, w, E, w))
    lines.flush()
    # CROSSHAIR: optics/textures/crosshair_static_reddot_dot_01, crosshair_sniper_01, crosshair_static_midpower_scope
    words = {'static', 'dynamic', 'dot', 'sniper', 'scope', 'support', 'screen', 'circle', 'cross', 'ring', 'chevron'}
    for cat, leaf in att:
        if cat.startswith('optics'):
            words |= set(leaf.split('_'))
    for n in names:
        if '/crosshair_' in n:
            words |= set(split(n)[1].split('_'))
    words = sorted(w for w in words if not w.isdigit())
    T = E + 'attachment/optics/textures/crosshair_'
    prod(Em, [T + a for a in ('', 'static_', 'dynamic_')], words, [''] + ['_' + w for w in words],
         ('', '_01', '_02', '_03', '_04', '_05'))
    for s in ('circle', 'square', 'rectangle', 'round', 'screen', 'oval', 'wide', 'scope', 'lens', 'hex'):
        Em.line('content/art_shared/textures/%s_lens_occlusion' % s)
    # SCENE: a unit's node-2 (scene) name, once cracked as thin32 (gputhin group mode: thin(X) = node 2
    # and thin(g_X...) = another node), placed in every known folder: duo_sniper_scope, faf_standard_missile_projectile
    sc = _unit_scenes(c)
    dirs = sorted({split(n)[0] for n in names})
    prod(Em, [d + '/' for d in dirs], [s for u, s in sorted(sc.items()) if u not in c.n64])


def murmur64_hex(s):
    return '%016x' % murmur64(s)


RULES = {'mat0': gen_mat0, 'mat': gen_mat, 'slot': gen_slot, 'archslot': gen_archslot, 'weapon': gen_weapon,
         'speedtree': gen_speedtree, 'subfolder': gen_subfolder, 'display': gen_display, 'weapon2': gen_weapon2}
# run only when named (`gen custlib`): CUSTLIB's lists are constant (474k, the same every round: one run is enough);
# UI2 (188M, 69% of the stream) is the `uipath` big job, so only its new lines are hashed
BY_NAME = {'ui2': gen_ui2, 'custlib': gen_customization}


def gen(which=None, E=None):
    """Run the rules (all, or those in `which`) into E (default: text lines on stdout)."""
    own = E is None
    E = E or Emit()
    refresh()
    c = Ctx()
    for k, f in list(RULES.items()) + list(BY_NAME.items()):
        if (which and k not in which) or (not which and k in BY_NAME):
            continue
        f(c, E)
    if own:
        E.close()


def gen_batch(path, which=None):
    """The same candidates as `gen`, written as products for `namehash batch` (common.Emit)."""
    E = Emit(path)
    gen(which, E)
    E.close()


# ------------------------------------------------------------------------------------------------ slot cracking
def slots():
    """Candidates for unresolved unit material-slot thin hashes; run: textures.py slots | hashprobe <t> -thin.
    Writes the thin targets file to context/textures/slot_targets.tsv first (pass it to hashprobe)."""
    c = Ctx()
    unres = {k for u, k, m in tsv(os.path.join(CTX, 'unit_slots.tsv')) if k not in c.n32}
    with open(os.path.join(CTX, 'slot_targets.tsv'), 'w') as o:
        o.write(''.join('slot\t32\t%s\n' % k for k in sorted(unres)))
    sys.stderr.write('unresolved slot hashes %d -> %s\n' % (len(unres), os.path.join(CTX, 'slot_targets.tsv')))
    toks = [l.strip() for l in open(TOKENS)][:3000]
    words = set(toks) | {strip_m(s) for s in slot_vocab(c)}
    for n in c.n64.values():
        if '/' in n:
            b = split(n)[1]
            words.add(b)
            words.add(strip_m(b))
    for w in words:
        out('%s\nm_%s\n%s_mat\nm_%s1\n%s1\n' % (w, w, w, w, w))
    top = toks[:1500]
    for a in top:
        out(''.join('m_%s_%s\n%s_%s\n' % (a, b, a, b) for b in top))


def slots_accept(hits_path):
    """hashprobe -thin output -> slot_names_cracked.tsv (lowercase identifiers only; shortest name per hash)."""
    best = {}
    for p in tsv(hits_path):
        if len(p) >= 3 and len(p[1]) == 8 and re.fullmatch(r'[a-z][a-z0-9_]*', p[2]):
            if p[1] not in best or len(p[2]) < len(best[p[1]]):
                best[p[1]] = p[2]
    with open(os.path.join(CTX, 'slot_names_cracked.tsv'), 'w') as o:
        o.write(''.join('%s\t%s\n' % kv for kv in sorted(best.items())))
    print('slot names accepted', len(best))


# ------------------------------------------------------------------------------------------------ big searches
def big():
    refresh()
    c = Ctx()
    P = os.path.join(WORK, 'patterns', 'big-textures')
    os.makedirs(P, exist_ok=True)
    toks = [l.strip() for l in open(TOKENS)]
    cmds = []

    def part(name, lines):
        path = os.path.join(P, name)
        with open(path, 'w', encoding='utf-8') as o:
            o.write(''.join(l + '\n' for l in sorted(set(lines))))
        return path

    def rel(p):
        return os.path.relpath(p, ROOT).replace('\\', '/')

    def cmd(tag, *files):
        cmds.append('%s product %s %s 8 %s' % (
            rel(paths.NAMEHASH), rel(paths.TARGETS), rel(os.path.join(paths.PATTERNS, 'textures-big-%s-hits.tsv' % tag)),
            ' '.join(rel(p) for p in files)))
    # DIRSLOT: every folder x {textures/, /, materials/} x slot names x suffixes
    dirs = set(l.strip() for l in open(os.path.join(WORK, 'dirs.txt')) if l.strip())
    for n in c.n64.values():
        if n.startswith('content/') and '/' in n:
            dirs.add(split(n)[0])
    D2 = set()
    for d in dirs:
        par, _, last = d.rpartition('/')
        D2.add(par if last in ('textures', 'materials', 'material', 'texture', 'textures_packed') + STRIPS else d)
    pre = [d + s for d in D2 for s in ('/textures/', '/', '/materials/')]
    cmd('dirslot', part('dirslot_dirs.txt', pre), part('dirslot_slots.txt', slot_vocab(c)),
        part('dirslot_suf.txt', DIRSLOT_SUF))
    # CONTEXT / LUT anchors: every (folder, base) from material, sibling and unit context x '' / _tok / _NN x suffixes
    AF = arch_folders(c)
    anchors, sufs = set(), set()
    for m in list(c.M):
        tgt = [s for s, v in c.M[m] if not c.name(v) and c.use[v] < 20]
        if not tgt:
            continue
        for F, B in (sources_mat(c, m), sources_slot(c, m), sources_arch(c, m, AF)):
            for f in F:
                for b in B:
                    anchors.add(f + '/' + b)
        for s in tgt:
            sufs.update(c.suffixes(s)[:8])
    mid = ['<empty>'] + ['_' + t for t in toks[:400]] + ['_%02d' % i for i in range(11)]
    cmd('context', part('context_anchors.txt', anchors), part('context_mid.txt', mid),
        part('context_suf.txt', list(sufs) + ['<empty>']))
    # TERRAIN
    folders, prefixes, words = set(), set(), collections.Counter()
    sx = {s.strip('_') for s in TERRAIN_SUF} | {'lowres', 'graded', 'albedo', 'nar', 'pnrb'}
    for n in c.n64.values():
        if 'terrain_materials' not in n or not n.startswith('content/'):
            continue
        d, b = split(n)
        folders |= {d} if split(d)[1] in SUBS else {d + '/' + x for x in SUBS}
        tk = [x for x in strip_m(b).split('_') if x not in sx]
        if tk:
            prefixes.add(tk[0])
            words.update(tk[1:])
    W = [w for w, _ in words.most_common()]
    bodies = set(W) | set(toks[:5000]) | {a + '_' + b for a in W for b in toks[:1500]}
    cmd('terrain', part('terrain_pre.txt', [f + '/' + p + '_' for f in folders for p in prefixes]),
        part('terrain_body.txt', bodies), part('terrain_suf.txt', TERRAIN_SUF))
    # UI: prefixes x tokens and token pairs (two runs: single tokens / pairs)
    up = part('ui_pre.txt', ui_prefixes(c))
    cmd('ui1', up, part('ui_tok.txt', toks[:200000]))
    cmd('ui2', up, part('ui_tokA.txt', toks[:2000]), part('ui_us.txt', ['_']), part('ui_tokB.txt', toks[:2000]))
    # UIPATH (the gen rule UI2): content/ui prefixes x every path component of every known name
    cmd('uipath', up, part('uipath_comp.txt', path_components(c)))
    print('\n'.join(cmds))



def gen_envlut(c, E):
    """ENVLUT: plain-asset material LUTs (material_lut slot 7e662968) from the
    material's own name: asset folder (material folder minus materials/material/textures) x {'', textures/,
    textures/<stem>/, materials/, material/} x stems (material leaf, m_ dropped, _standard / _NN / _variation dropped,
    cy_ / se_ added) x LUT endings (_strip, _strip_array, _striparray, _array, + _variation / _NN / _02). Hits:
    tcs_tower_01..03 (textures/<stem>/<stem>_strip_array), cy_scaffolding_walkway_01_array (cy_ added),
    se_sandbag_striparray / cyborg_factory_chimney_striparray (_striparray spelling)."""
    path = os.path.join(CONTEXT, 'materials', 'materials.tsv')
    if not os.path.exists(path):
        return
    ends = ['_strip', '_strip_array', '_striparray', '_array', '_strip_variation', '_strip_array_variation',
            '_striparray_variation', '_strip_02', '_strip_array_02', '_strip_01', '_strip_array_01', '_lut', '']
    for line in open(path):
        p = line.rstrip('\n').split('\t')
        if len(p) < 3 or '7e662968:' not in p[2]:
            continue
        lut = p[2].split('7e662968:')[1][:16]
        if lut in c.n64 or p[0] not in c.n64:
            continue
        d0, b = split(c.n64[p[0]])
        d, sub = asset_of(d0)    # <A>/materials/<sub>/m_x -> <A>/textures[/<sub>]
        while split(d)[1] in ('materials', 'material', 'textures', 'texture'):
            d = split(d)[0]
        st = {b, strip_m(b)}
        for x in list(st):
            for r in (r'_standard$', r'_\d+$', r'_variation$'):
                st.add(re.sub(r, '', x))
        for x in list(st):
            st |= {'cy_' + x, 'se_' + x}
        dirs = [d, d + '/textures', d + '/materials', d + '/material'] + [d + '/textures/' + s for s in sorted(st)]
        if sub:
            dirs += [d0, d + '/textures/' + sub]
        prod(E, [dd + '/' for dd in dirs], st, ends)


RULES['envlut'] = gen_envlut


def gen_tokrun(c, E):
    """TOKRUN: asset-folder textures whose stem is a token run / reordering of the
    material stem, and unit-subfolder materials. Material <A>/materials/[m_]<w1_..._wn>[_standard] -> textures
    <A>/textures/[<core>/]<core>{_nac,__array,_nar,_emissive}, core = any contiguous token run (rails_door_01 from
    floor_rails_door_01, planet_killer from se_destroyer_supportcannon_planet_killer), any 2-3 token permutation for
    stems of <= 4 tokens (plattform_hangar_01 from hangar_plattform_01), the parent folder word + core
    (m_logistics_area_wall_standard), and the names of units using the material. Known unit <d>/<l> ->
    <d>/<l>/materials/m_<l>_standard (cooling_server_01, floor_rails_door_01, welding_tool). ~150M on the ship
    archives, 33 hits there (with the env_ship product run)."""
    import itertools
    SUF = {'base_data': ['_nac'], 'id_masks_array': ['__array'], 'normal_xy_ao_rough_map': ['_nar'],
           'emissive_f_stop_10_intensity_map': ['_emissive']}
    users = collections.defaultdict(set)
    for m, rs in c.slots.items():
        for u, s in rs:
            if u in c.n64:
                users[m].add(split(c.n64[u])[1].lower())
    for m, rs in c.M.items():
        want = [s for s, t in rs if t not in c.n64 and s in SUF]
        if not want or m not in c.n64 or '/armor/' in c.n64[m]:
            continue
        d, b = split(c.n64[m].lower())
        a, sub = asset_of(d)     # <A>/materials/<sub>/m_x -> <A>/textures[/<sub>]
        while split(a)[1] in ('materials', 'material', 'textures', 'texture'):
            a = split(a)[0]
        w = re.sub(r'_standard$', '', strip_m(b)).split('_')
        C = {'_'.join(w[i:j]) for i in range(len(w)) for j in range(i + 1, len(w) + 1)} | users[m]
        if sub and '/' not in sub:
            C.add(sub)
        if len(w) <= 4:
            for k in (2, 3):
                C |= {'_'.join(p) for p in itertools.permutations(w, k)}
        for x in a.split('/')[-2:]:
            C |= {x + '_' + y for y in list(C)}
        ends = [e for s in want for e in SUF[s]]
        dirs = [a + '/textures'] + [a + '/textures/' + x for x in sorted(C)]
        prod(E, [dd + '/' for dd in dirs], C, ends)
    for u in sorted({u for rs in c.slots.values() for u, s in rs if u in c.n64}):
        d, l = split(c.n64[u].lower())
        E.lines('%s/%s/materials/%s%s_standard' % (d, l, p, l) for p in ('m_', ''))


RULES['tokrun'] = gen_tokrun


def _stems(x):
    s = {x, strip_m(x)}
    for y in list(s):
        s.add(re.sub(r'_standard$', '', y))
    return {y for y in s if y}


def matstrip_cands(n, users=()):
    """MATSTRIP candidates (folder prefixes, leaves) for the material named n: <A>/material_strip[s]/[<sub>/]<leaf>."""
    d, leaf = split(n)
    A, sub = asset_of(d)
    a = split(A)[1]
    core = _stems(leaf) | (_stems(sub) if sub else set())
    for u in users:
        core |= _stems(u)
    core |= {a + '_' + x for x in list(core) if not x.startswith(a)}
    leaves = core | {'m_' + x for x in core} | {x + '_standard' for x in core} | {x + '_strip' for x in core}
    subs = core | {'standard', a + '_standard', a}
    folders = [A + k for k in ('/material_strips/', '/material_strip/')]
    folders += [f + s + '/' for f in folders for s in subs]
    return sorted(folders), sorted(leaves)


def gen_matstrip(c, E):
    """MATSTRIP: material_lut colour strips of named non-armor materials in the asset's
    material_strips folder (armor strips are armor.py's). Leave-one-out 411/499 named non-armor strips."""
    users = collections.defaultdict(set)
    for m, rs in c.slots.items():
        for u, s in rs:
            if '/' in c.name(u):
                users[m].add(split(c.name(u))[1])
    for m, rs in c.M.items():
        n = c.name(m)
        if '/' not in n or '/armor/' in n or n.startswith('content/art_shared/'):
            continue
        if not any(s == 'material_lut' and not c.name(v) for s, v in rs):
            continue
        prod(E, *matstrip_cands(n, users[m]))


RULES['matstrip'] = gen_matstrip


def gen_tilerdata(c, E):
    """TILERDATA: shared customization weathering tilers in
    content/art_shared/textures/<material>_tiler_<variant>_data (dirt_tiler_00_data = weathering_dirt, mud_tiler_00_data
    = weathering_special, blood_tiler_generic_data = blood/bug splatter, damage_tiler_generic_data). Tokens x variants
    (NN, generic, default ...) x a few suffixes. ~0.5M, 4 hits on first run."""
    toks = [l.strip() for l in open(TOKENS)][:3000] if os.path.exists(TOKENS) else []
    V = ['%02d' % i for i in range(10)] + ['generic', 'default', 'base', 'dark', 'light', 'human', 'bug', 'bot', 'squid']
    S = ['_data', '_nac', '_nar', '_mask', '']
    for r in ('content/art_shared/textures/',):
        prod(E, [r + t + '_tiler_' for t in toks], V, S)


RULES['tilerdata'] = gen_tilerdata


def gen_crosshair(c, E):
    """CROSSHAIR: reticle textures of optics lens/screen materials (slot reticle_texture) =
    attachment/optics/textures/crosshair_[static_|dynamic_]<stem>[_NN][_mask], stem = the material leaf without
    m_optics_ / _lens / _screen, its token subsets, or optic words (crosshair_support_01_mask = m_optics_support_lens,
    crosshair_midpower_scope_mask = m_optics_midpower_scope_lens, crosshair_static_targeting_scope = smart pistol/faf
    screen). ~60k."""
    import itertools
    D = 'content/fac_helldivers/equipment/attachment/optics/textures/crosshair_'
    W = {'scope', 'targeting', 'sniper', 'support', 'reddot', 'dot', 'holo', 'holographic', 'reflex', 'lowpower',
         'midpower', 'highpower', 'screen', 'lens', 'smart', 'pistol', 'missile', 'railgun', 'thermal', 'ion'}
    for m, rs in c.M.items():
        if not any(sn == 'reticle_texture' for sn, _ in rs):
            continue
        n = c.name(m)
        stems = set(W)
        if n:
            leaf = n.rsplit('/', 1)[-1]
            leaf = re.sub(r'^m_(optics_)?', '', leaf)
            leaf = re.sub(r'_(lens|screen)$', '', leaf)
            t = leaf.split('_')
            for k in range(1, min(len(t), 5) + 1):
                for sub in itertools.combinations(t, k):
                    stems.add('_'.join(sub))
        stems2 = stems | {a + '_' + b for a in W for b in W if a != b}
        nums = [''] + ['_%02d' % i for i in range(6)]
        prod(E, [D + p for p in ('', 'static_', 'dynamic_')], stems2, nums, ('', '_mask'))


RULES['crosshair'] = gen_crosshair


def gen_propagate(c, E):
    """PROPAGATE (S5): textures whose leaf holds a word seen in at most two named leaves
    of the index (newlights_nac, t_spark_streak_01, pro_se_1, chemtrails_01: words no list has, found by the sibling
    solve; the tokenedit jobs only carry words seen twice or more). Such a word is put into / in place of the same
    token of every sibling leaf of its folder and in front of it, the leaf itself is tried in every named sibling asset
    folder (vehicles/frv/textures/newlights_nac -> vehicles/frv_heavy/textures/newlights_nac), and its number tokens are
    swept 00..12 (chemtrails_00, _02 ...). Same generator as materials.py `propagate` (materials.propagate_parts)."""
    import materials as _m
    names = [c.n64[h] for (t, h) in c.res if t == 'texture' and h in c.n64]
    for parts in _m.propagate_parts(names, set(c.n64.values())):
        prod(E, *parts)


RULES['propagate'] = gen_propagate


SKINMASK_PRE = ('patternmask_', 'pattermask_', 'pattern_', 'pattern_mask_')
SKINMASK_END = ('_array', '__array')
SKINMASK_PART = {'frv_body': ('frv_wheels', 'frv_wheel', 'frv_flamer', 'frv_heavy', 'frv_supply')}


def skinmask_cands(strip):
    """SKINMASK candidates (folders, leaves) for one named vehicle / hellpod colour strip <R>/<asset>/.../
    material_strips/<skin folder>/<leaf>."""
    d, leaf = split(strip)
    sf = split(d)[1]
    stems = {leaf, sf}
    t = leaf.split('_')
    if len(t) > 2:
        stems.add('_'.join(t[1:]))                      # cw_ml_racing_black -> ml_racing_black
    for a, bs in SKINMASK_PART.items():
        if leaf.startswith(a + '_'):
            stems |= {b + leaf[len(a):] for b in bs}
    leaves = {p + s + e for p in SKINMASK_PRE for s in stems for e in SKINMASK_END}
    # tank warbond style: <skin>_pattern_array, skin = the folder name without its leading vehicle token(s)
    ft = sf.split('_')
    for i in range(0, min(len(ft), 4)):
        leaves |= {'_'.join(ft[i:]) + '_pattern' + e for e in SKINMASK_END}
    folders = {d + '/'}
    # the same skin folder under sibling assets (frv -> frv_heavy, frv_supply keep the part's mask in their own tree)
    m = re.match(r'^(.*/)([^/]+)(/(?:.*/)?material_strips/[^/]+)$', d)
    return m, folders, leaves


def gen_skinmask(c, E):
    """SKINMASK: vehicle and hellpod skin pattern masks live in the skin's colour-strip folder as
    patternmask_<strip leaf>(_array|__array) (101 of 104 masks; one `pattermask_` typo, cw_ml -> ml, frv_body ->
    frv_wheels / frv_flamer / frv_heavy / frv_supply, the last two under the sibling asset's own material_strips tree),
    or <skin>_pattern_array (tank warbond skins), or pattern_<leaf>__array (cw_ac chief green). Every named strip under
    vehicles/ or hellpod/ is tried, so a new skin's masks fall out as soon as its strips are named. ~1e4-1e5."""
    roots = ('content/fac_helldivers/vehicles/', 'content/fac_helldivers/hellpod/')
    assets = collections.defaultdict(set)               # parent folder -> asset folder names
    strips = []
    for n in c.n64.values():
        if n.startswith(roots) and '/material_strips/' in n:
            strips.append(n)
            m = re.match(r'^(.*/)([^/]+)/(?:.*/)?material_strips/', n)
            if m:
                assets[m.group(1)].add(m.group(2))
    for n in strips:
        m, folders, leaves = skinmask_cands(n)
        if m:
            tok = m.group(2).split('_')[0]
            for sib in assets[m.group(1)]:
                if sib != m.group(2) and sib.split('_')[0] == tok:
                    folders.add(m.group(1) + sib + m.group(3) + '/')
        prod(E, sorted(folders), sorted(leaves))


RULES['skinmask'] = gen_skinmask


def slotpart_cands(unit_name, slot):
    """SLOTPART candidates for an unnamed material in mesh slot `slot` (m_<word>) of the named unit: lists of
    (folders, leaves) products for the material, its textures and its colour strips."""
    w = strip_m(slot)
    A = split(unit_name)[0]
    P, a = split(A)
    t = a.split('_')
    runs = ['_'.join(t[:i]) for i in range(1, len(t) + 1)]
    abbr = {''.join(x[0] for x in t[:i]) for i in range(2, len(t) + 1)}          # combat_walker -> cw
    pre = set(runs) | abbr
    homes = {A} | {P + '/' + p + '_' + w for p in pre} | {P + '/' + w}
    stems = {w} | {p + '_' + w for p in pre}
    mats = {x + s + e for s in stems for x in ('', 'm_') for e in ('', '_standard')}
    out = [(sorted(h + '/' + k + '/' for h in homes for k in ('materials', 'material')), sorted(mats)),
           (sorted(h + '/textures/' for h in homes),
            sorted(x + s + e for s in stems for x in ('', 'm_', 'id_') for e in ('_nac', '__array', '_array', '_cfd', '_nar'))),
           (sorted(h + '/material_strips/' for h in homes),
            sorted({s + v + '/' + s + v for s in stems for v in ('', '_standard')} |
                   {s + v for s in stems for v in ('', '_standard')}))]
    return out


def gen_slotpart(c, E):
    """SLOTPART: an unnamed material on a NAMED unit whose mesh slot name is known (thin32 of
    the DCC material name: m_shoulder, m_weapon, m_ammobox ...) is a part with its own sibling folder named
    <family>_<slot word>, files <abbr>_<slot word>: unit vehicles/combat_walker_flamethrower/..., slot m_shoulder ->
    vehicles/combat_walker_shoulder/{materials/cw_shoulder_standard, textures/cw_shoulder_nac|__array,
    material_strips/cw_shoulder_standard/cw_shoulder_standard}. Family = leading token runs of the unit's folder,
    abbr = their initials. Gear trees only. Skin strips of the part then follow from the skin rules."""
    seen = set()
    for m, rs in c.slots.items():
        if c.name(m):
            continue
        for u, s in rs:
            n = c.name(u)
            if not s or not n.startswith('content/fac_helldivers/') or n.count('/') < 3:
                continue
            key = (split(n)[0], s)
            if key in seen:
                continue
            seen.add(key)
            for folders, leaves in slotpart_cands(n, s):
                prod(E, folders, leaves)


RULES['slotpart'] = gen_slotpart


if __name__ == '__main__':
    a = sys.argv[1] if len(sys.argv) > 1 else 'gen'
    if a == 'extract':
        extract()
    elif a == 'gen':
        gen(set(sys.argv[2:]) or None)
    elif a == 'gen-batch':
        gen_batch(sys.argv[2], set(sys.argv[3:]) or None)
    elif a == 'slots':
        slots()
    elif a == 'slots-accept':
        slots_accept(sys.argv[2])
    elif a == 'big':
        big()
    elif a == 'tokens':
        tokens()
    else:
        sys.exit(__doc__)
