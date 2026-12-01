#!/usr/bin/env python3
"""Name rules for helldiver armor / helmet / cape resources (units, bones, textures of armor sets and capes).

  python armor.py extract   # decode generated_customization_armor_sets (data library) into context/armor/
  python armor.py gen       # candidates on stdout (current known names are read fresh) -> | hashprobe
  python armor.py gen-batch <file> [rule ...]   # the same candidates as products for `namehash batch` (gpuloop)
  python armor.py big       # write part files for the product tool and print the commands

Context (extract): every HelldiverCustomizationKit (422 on build 26568081): kit id (thin32 of a codename such as
armor_warbond_shark_1 / cape_standard_03), type (Armor/Helmet/Cape), package (= archive id), and every piece: body
type (Any/Stocky/Slim), slot, piece type, unit hash, and the kit's LUT / decal texture hashes.
-> context/armor/kits.tsv, context/armor/pieces.tsv.

Scheme:
  content/fac_helldivers/armor/<set>/<piece>                         unit (+ bones of the same name)
  content/fac_helldivers/armor/<set>/materials/<unit slot>           material   (materials.py rule_armor)
  content/fac_helldivers/armor/<set>/textures/<set>_<part>_nac|__array  texture  (textures.py FOLDERBASE)
  <set>   = <role>_<weight> (shock_trooper_heavy, chem_trooper_alt_medium), warbond_<NN>_<n|0n>, warbond_<codename>_<n>
  <piece> = helmet[_vN], arm_l/r, leg_l/r, leg_undergarment_l/r, shoulder_l/r_male/female, torso_male/female,
            torso_undergarment_*, legs_hips_*, legs_hips_undergarment_*, torso_kit[_N]_*, legs_hips_kit[_N]_*, leg_l/r_kit
  capes:    content/fac_helldivers/capes/textures/<cape kit name>_nac | _gradient (cape kit names are the thin32 kit
            ids: cape_NN, cape_standard_NN, cape_<set>_01, cape_warbond_<NN>_<n>; codename warbonds also appear under
            their number: spec_ops = 17, jungle = 18, siege = 19).

Rules (hits = build 26568081):
  PIECES  every known set folder x every known piece leaf (+ _N / _vN / <leaf>_vN variants, torso_arm_<l|r>_<g> arm
          undergarments). With SETS, reproduces the 1,733 / 2,003 armor units (+166 bones) named so far; one
          candidate set (~500) per new set folder.
  SETS    set-folder discovery probed with /helmet and /torso_male: <word>_<weight>, <word>_variant|_alt_<weight>,
          curated word pairs + weight, warbond_<n>_<m> with super_ / armor_ / helmet_ prefixes (super_warbond_12_1,
          armor_warbond_10_01), and variants of known sets: <stem>_<word>[_weight|_variation], <set>_v2|_variation
          (ammo_support_desert_heavy, combat_medic_bonesnapper, battle_master_variation, viper_commando_medium_v2).
          ~4.3M candidates, ~40 s (example timing).
  CAPES   capes/textures/<cape kit name><suffix> for cape kit names known as thin32 names (+ warbond number aliases).
          2 hits (cape_51_nac, cape_warbond_17_2_gradient).
Materials / textures of new sets come from materials.py rule_armor and textures.py FOLDERBASE (114 materials and
104 textures for those 30 sets).
Big searches (`big`): two-word set folders <w1>_<w2>[_<weight>] over the top 30k tokens (7.2G, 1 hit:
dune_strider_medium); three-word sets over ~750 role words (2.1G, 19 hits) are what found the variant forms.
Forms outside the role + weight scheme: event/collab sets lunar_new_year_1, nacho_armor_01/02; descriptive
sets protector_of_super_earth, nuclear_commando_heavy, trophy_hunter_medium, combat_engineer_tactician_light;
accessories in <set>/kits/<leaf>; helmet_<descriptor>; kit set_id/dlc_id = thin32 of '<folder stem>_set' (older) or
'set_<codename>' (newer); kit packages = packages/generated/armor_kits/<codename> (gen_packages).
Kit LUTs (context/armor/pieces.tsv): material_lut 1,134 distinct textures, pattern_lut 20, cape_lut 116,
decal_scalar_fields 120; MATERIAL_STRIPS and CAPE_FOLDERS name most of them (<set>/material_strips/...,
capes/cape_strips/, capes/id_alpha_maps/). Not found: the rest of the kit LUTs (games/hd2/areas/armor-luts.md),
attachment packages.
Every armor set folder is named. Some sets are only reachable through localization keys and shared-piece families,
e.g. SA-25 battle_hardened_medium, SA-12 battle_hardened_variant_medium, CM-10
combat_medic_infiltrator_medium_v2, I-09 chem_trooper_alt_medium, I-92 combat_mechanic_fire, I-44
ammo_support_desert_heavy, I-102 flametrooper, IX-Voidwalker
helmet_special_season_alfa_1. Their forms are in PIECES / SETS: kit-pattern undergarment leaves, folder==file one-offs,
passive words, <word>trooper compounds.
More rules:
  SET_TEXTURES  (gen_set_textures / set_bases; ~600 textures, ~30 materials) textures named after a fused / reordered /
          prefixed base or the Maya scene name (warmachine_armor_helmet_nac, heavyinfantry_armor_torso_nac,
          helmet_warbond_sniper_1_nac, id_winterwarrior_*, pattern_mask_standard_medium_arms_array,
          patternmask_11_1_helmet__array, m_nuclearcommando_helmet__array).
  MATERIAL_STRIPS  colour strips <set>/material_strips[/<sub>]/[m_][<base>_]<part>[_standard], the set's material
          leaves, every named strip leaf in every set (borrowed pieces), kits/ subfolders; subfolders, parts and leaves
          learned from the index (strip_index). 10-fold holdout: part 1 rebuilds 93.7% of the named strips.
  CAPE_FOLDERS  capes/cape_strips/, capes/material_strips/[_<colour>], capes/id_alpha_maps/[_idxa] x cape names in
          their mixed spellings (cape_names); gen_capes keeps to the suffixes named in capes/textures/.
  TEXTURE_COPIES  <set>/textures/<sub>/<named texture leaf> (version_2, pattern, patterns), *_version_2_standard materials.
  Set aliases are learned from named textures (set_aliases); per-set products are joined across sets (GPU, not ~1,860
  small host products); gen_kitids is not run in the rounds (no kit-id targets); big(): set discovery probed with the
  strip paths most sets share (strip-only set folders).
"""
import os as _os, sys as _sys  # noqa: E401
_d = _os.path.dirname(_os.path.abspath(__file__))
while not _os.path.isfile(_os.path.join(_d, 'loop', 'paths.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'loop'))
import paths  # noqa: E402
import collections
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import WORK, CONTEXT, Emit, datalib_decode, load_known, murmur64  # noqa: E402

# ---- one place for build-specific inputs ----
DATALIB = os.environ.get('HD2_DATALIB', paths.DATALIB)
TOKENS = os.path.join(CONTEXT, 'textures', 'tokens.txt')
CTX = os.path.join(CONTEXT, 'armor')
ROOT = 'content/fac_helldivers/armor/'
CAPE_ROOT = 'content/fac_helldivers/capes/'
CAPES = CAPE_ROOT + 'textures/'
WEIGHTS = ('_light', '_medium', '_heavy')
# probe leaves for set discovery; right-side probes find partial sets (generic_military_medic_forest,
# war_machine_heavy_v2 hold no helmet / torso)
SET_PROBES = ('/helmet', '/torso_male', '/shoulder_r_male', '/torso_arm_r_male')
WARBOND_ALIAS ={'spec_ops': '17', 'jungle': '18', 'siege': '19'}
HELMET_WORDS = ('gasmask', 'gas_mask', 'mask', 'visor', 'open', 'closed', 'hood', 'cap', 'hat', 'alt', 'variant',
                'helm', 'respirator', 'goggles', 'scarf')
# event / collab set folders: lunar_new_year_1 (DP-8 Mountain-Scaled), nacho_armor_01/02 (Halo ODST)
EVENT_WORDS = ('lunar_new_year', 'new_year', 'chinese_new_year', 'halloween', 'christmas', 'xmas', 'winter_event',
               'holiday', 'anniversary', 'liberty_day', 'super_citizen', 'deluxe', 'preorder', 'pre_order', 'twitch',
               'promo', 'collab', 'odst', 'halo', 'killzone', 'helghast', 'nacho')

# NATO-alphabet style season codenames of special_season items (zenith, alfa seen)
SEASON_WORDS = ('alfa', 'alpha', 'bravo', 'charlie', 'delta', 'echo', 'foxtrot', 'golf', 'hotel', 'india', 'juliett',
                'juliet', 'kilo', 'lima', 'mike', 'november', 'oscar', 'papa', 'quebec', 'romeo', 'sierra', 'tango',
                'uniform', 'victor', 'whiskey', 'xray', 'yankee', 'zulu', 'zenith', 'nadir', 'apex', 'omega')
# internal passive names (generated_customization_armor_sets / passive records) used as folder words: the SA-25 /
# SA-12 folders are battle_hardened_medium / battle_hardened_variant_medium (BattleHardened = Servo-Assisted)
PASSIVE_WORDS = ('base', 'battle_hardened', 'combat_engineer', 'combat_medic', 'experimental', 'fire_resistant',
                 'fire_support', 'gas_resistance', 'hero', 'reduced_pain_flinch', 'tactician', 'ammo_support',
                 'constitution', 'driver', 'dust_devil', 'elemental_resistance', 'homeland_advantage', 'jungle',
                 'kevlar', 'mech', 'nacho', 'postmortem_explosion', 'quick_shot', 'shark', 'siegebreakers', 'sniper',
                 'spec_ops', 'strong_limbs', 'tank', 'trench_heavy', 'trench_light', 'trench_medium')



# ------------------------------------------------------------------------------------------------ extract
def extract():
    os.makedirs(CTX, exist_ok=True)
    tmp = os.path.join(CTX, 'dl')
    datalib_decode(DATALIB, tmp, ['generated_customization_armor_sets'], who='armor.py')
    d = json.load(open(os.path.join(tmp, 'generated_customization_armor_sets.json'), encoding='utf-8'))
    n64, n32 = load_known()
    fields = ('material_lut', 'pattern_lut', 'cape_lut', 'cape_gradient', 'cape_nac', 'decal_scalar_fields',
              'base_data', 'decal_sheet', 'tone_variations')

    def num(v):
        """The decoder writes a 32-bit value whose thin hash is a known name as '~name', an unnamed enum value as
        '#N' and big values as '0x..': back to the number."""
        if isinstance(v, int):
            return v
        if isinstance(v, str) and v.startswith('~'):
            return murmur64(v[1:]) >> 32
        if isinstance(v, str) and v.startswith('#'):
            return int(v[1:].lstrip('old'))
        if isinstance(v, str) and v.startswith('0x'):
            return int(v, 16)
        return 0

    def hx(v):
        if isinstance(v, str) and v.startswith('0x'):
            return v[2:]
        if isinstance(v, str) and v:
            return '%016x' % murmur64(v)
        return ''
    with open(os.path.join(CTX, 'kits.tsv'), 'w', encoding='utf-8', newline='\n') as ok, \
            open(os.path.join(CTX, 'pieces.tsv'), 'w', encoding='utf-8', newline='\n') as op:
        ok.write('type\tkit_id\tkit_name\tpackage\tset_id\tdlc_id\n')
        op.write('kit_id\tbody\tslot\tpiece_type\tweight\tunit\t' + '\t'.join(fields) + '\n')
        for inst in d:
            v = inst['value']
            kid = '%08x' % num(v['id'])
            ok.write('%s\t%s\t%s\t%s\t%d\t%d\n' % (v['type'], kid, n32.get(kid, ''), hx(v['package']), num(v['set_id']),
                                                   num(v['dlc_id'])))
            for bt in v['body_types']:
                for p in bt['pieces']:
                    op.write('\t'.join([kid, bt['type'], p['slot'], p['type'], p['weight'], hx(p['path'])] +
                                       [hx(p.get(f, 0)) for f in fields]) + '\n')
    print('context written to', CTX)


def tsv(name):
    p = os.path.join(CTX, name)
    if not os.path.exists(p):
        return []
    rows = [l.rstrip('\n').split('\t') for l in open(p, encoding='utf-8')]
    return rows[1:]


# ------------------------------------------------------------------------------------------------ helpers
class Ctx:
    """Known names / sets / kits, and E: the Emit every rule writes its candidates to."""
    def __init__(self, E=None):
        self.E = E
        self.n64, self.n32 = load_known()
        self.sets, self.leaves = set(), set()
        self.rows = []   # every armor name below ROOT, split at '/'
        for nm in self.n64.values():
            if nm.startswith(ROOT):
                rest = nm[len(ROOT):].split('/')
                self.rows.append(rest)
                self.sets.add(rest[0])
                if len(rest) == 2:
                    self.leaves.add(rest[1])
        self.cache = {}
        self.kits = tsv('kits.tsv')
        for k in self.kits:   # kit names may be cracked after extract
            if not k[2] and k[1] in self.n32:
                k[2] = self.n32[k[1]]


def leaf_variants(leaves):
    out_ = set(leaves)
    for lf in leaves:
        lf = re.sub(r'_v\d+$', '', lf)
        m = re.match(r'(.*?)(_male|_female|_l|_r)?$', lf)
        stem, end = m.group(1), m.group(2) or ''
        stem = re.sub(r'_(\d+|v\d+)$', '', stem)
        out_.add(stem + end)
        for i in range(1, 6):
            out_.add('%s_%d%s' % (stem, i, end))
            out_.add('%s_v%d%s' % (stem, i, end))
            out_.add('%s%s_v%d' % (stem, end, i))
    return out_


# ------------------------------------------------------------------------------------------------ rules
def gen_pieces(c):
    base = {'helmet', 'torso_male', 'torso_female', 'arm_l', 'arm_r', 'leg_l', 'leg_r'}
    for g in ('male', 'female'):
        for s in ('l', 'r'):
            base.add('torso_arm_%s_%s' % (s, g))   # arm undergarments
        # kit-pattern undergarments (I-09 / I-92: legs_hips_undergarment_kit_1_male, also under kits/)
        base.add('legs_hips_undergarment_kit_' + g)
        base.add('torso_undergarment_kit_' + g)
    E = c.E
    leaves = leaf_variants(c.leaves | base)
    # accessories of the older sets live in a kits/ (once kit/) subfolder with ordinary piece leaves
    # (combat_medic_demolition/kits/leg_l, viper_commando_medium_v2/kit/helmet; 65 names)
    E.product([ROOT + s + k for s in sorted(c.sets) for k in ('/', '/kits/', '/kit/')], leaves)
    # helmet_<descriptor> (chem_trooper_medium/helmet_gasmask; its material slot is m_gasmask)
    E.product([ROOT + s + '/helmet_' for s in sorted(c.sets)], HELMET_WORDS)
    # one-off items repeat the folder as the file name (helmet_special_season_zenith_1/helmet_special_season_zenith_1,
    # IX-Voidwalker = helmet_special_season_alfa_1); probe every kit codename and season codename that way
    one = {k[2] for k in c.kits if k[2]}
    for cb in SEASON_WORDS:
        for t in ('helmet', 'armor', 'cape'):
            for n in range(1, 4):
                one.add('%s_special_season_%s_%d' % (t, cb, n))
    for n in sorted(one):
        E.line(ROOT + n + '/' + n)
        E.line(ROOT + n + '/helmet')


def set_words(c):
    words = set(PASSIVE_WORDS)
    for s in c.sets:
        for p in s.split('_'):
            if p.isalpha():
                words.add(p)
    tok = collections.Counter()
    for nm in c.n64.values():
        for t in re.split(r'[/_.]', nm):
            if re.fullmatch(r'[a-z]{3,}', t):
                tok[t] += 1
    common = [w for w, k in tok.most_common(3000)]
    return sorted(words), common


def set_forms(c):
    """Candidate set folders as (products, singles): products = lists of parts whose concatenations are folder names,
    singles = a set of folder names. gen_sets probes their union with unit leaves; big() probes the products with
    strip leaves (set discovery for strip-only folders)."""
    words, common = set_words(c)
    W = sorted(set(words) | set(common))
    forms = [(W, ('', '_variant', '_alt'), WEIGHTS),
             # pop-culture compounds: flametrooper (I-102), deathtrooper
             (W, ('trooper', 'soldier', 'guard'), ('', '_v2') + WEIGHTS),
             # role pairs: curated word x curated/common word
             ([a + '_' for a in words], words, WEIGHTS)]
    cand = set()
    wb = set()
    for n in range(1, 41):
        for m in ('1', '2', '3', '01', '02', '03'):
            wb.add('warbond_%d_%s' % (n, m))
            wb.add('warbond_%02d_%s' % (n, m))
    for k in c.kits:
        m = re.match(r'(?:armor|helmet|cape)_warbond_(.+)_(\d)$', k[2] or '')
        if m:
            wb.add('warbond_%s_%s' % (m.group(1), m.group(2)))
            wb.add('warbond_%s' % m.group(1))
    for w in wb:   # super_warbond_12_1, armor_warbond_10_01
        cand.add(w)
        for p in ('super_', 'armor_', 'helmet_'):
            cand.add(p + w)
    # collab / event codenames: <codename>_armor_0<n> (kit helmet_warbond_nacho_1 -> nacho_armor_01), <event>_<n>
    # (lunar_new_year_1)
    codes = set(EVENT_WORDS)
    for k in c.kits:
        m = re.match(r'(?:armor|helmet|cape)_(?:super_)?warbond_(.+)_(\d)$', k[2] or '')
        if m:
            codes.add(m.group(1))
    for cb in codes:
        for n in range(1, 5):
            for f in ('%s_armor_%02d', '%s_armor_%d', '%s_%d', '%s_%02d', '%s_helmet_%02d'):
                cand.add(f % (cb, n))
    # variants of known sets: <stem>_<word>[_weight|_variation], <word>_<stem>, <set>_v2
    # (ammo_support_desert_heavy, combat_medic_bonesnapper, battle_master_variation, viper_commando_medium_v2)
    stems = set()
    for s in c.sets:
        p = s.split('_')
        stems.add(s)
        stems.add(re.sub(r'_(light|medium|heavy|variation|variant|v\d)$', '', s))
        for i in range(1, len(p)):
            stems.add('_'.join(p[:i]))
    stems = sorted(s for s in stems if s and not s.isdigit())
    vw = sorted(set(words) | set(common[:1500]))
    forms.append((stems, ('', '_variation', '_v2', '_v3', '_variant') + WEIGHTS))
    forms.append(([st + '_' for st in stems], vw, ('',) + WEIGHTS + ('_variation',)))
    return forms, cand


def gen_sets(c):
    import itertools
    forms, cand = set_forms(c)
    cand = set(cand)
    for f in forms:
        cand.update(''.join(t) for t in itertools.product(*f))
    c.E.product([ROOT], cand - c.sets, SET_PROBES)


def gen_capes(c):
    names = {k[2] for k in c.kits if k[0] == 'Cape' and k[2]}
    for k in list(names):
        m = re.match(r'cape_warbond_([a-z_]+)_(\d)$', k)
        if m and m.group(1) in WARBOND_ALIAS:
            names.add('cape_warbond_%s_%s' % (WARBOND_ALIAS[m.group(1)], m.group(2)))
    for i in range(0, 100):
        names.add('cape_%02d' % i)
    for i in range(1, 40):
        for m in ('1', '2', '3'):
            names.add('cape_warbond_%02d_%s' % (i, m))
            names.add('cape_warbond_%d_%s' % (i, m))
    for s in c.sets:
        names.add('cape_' + re.sub(r'_(light|medium|heavy)$', '', s) + '_01')
    # capes/textures/ holds only _nac / _gradient / _cfd / _tear textures (cape_51_nac, standard_medium_cape_tear):
    # the suffixes are the last word of the named leaves there (cape_gradient_<core> is gen_cape_gradients'); no
    # _lut / _cape_lut / _decal / _decal_sheet / __array leaf is named there. Cape LUTs and id maps: gen_cape_folders.
    suf = set()
    for nm in c.n64.values():
        if nm.startswith(CAPES) and '/' not in nm[len(CAPES):]:
            lf = nm[len(CAPES):]
            m = re.search(r'_([a-z]+)$', lf)
            if m and not lf.startswith('cape_gradient_'):
                suf.add('_' + m.group(1))
    c.E.product([CAPES], names, sorted(suf or {'_nac', '_gradient'}))


def gen_packages(c):
    """Kit packages: packages/generated/armor_kits/<kit codename> (archive id = murmur64, kit id = thin32 of the same
    codename). Newer kits: <type>_warbond_<cb>_<n>, <type>_super_warbond_<x>_1, <type>_nacho_01, <type>_special_<x>,
    <type>_<set>_community; older capes: <x>_cape_NN (standard_cape_03, shocktrooper_cape_01). Base-game armor/helmet
    kit packages are unknown (233 packages named)."""
    pk = 'packages/generated/armor_kits/'
    names = {k[2] for k in c.kits if k[2]}
    stems = set()
    for s in c.sets:
        stems.add(s)
        stems.add(re.sub(r'_(light|medium|heavy)$', '', s))
    names |= {n[len(pk):] for n in c.n64.values() if n.startswith(pk)}
    for n in list(names):   # swap the kit type (armor_special_libertyday -> helmet_/cape_special_libertyday)
        m = re.match(r'(armor|helmet|cape)_(.+)$', n)
        if m:
            names.add(m.group(2))
            for t in ('armor', 'helmet', 'cape'):
                names.add(t + '_' + m.group(2))
                for i in range(1, 4):
                    names.add('%s_%s_%d' % (t, re.sub(r'_\d+$', '', m.group(2)), i))
    for t in ('armor', 'helmet', 'cape'):
        for n in range(0, 41):
            for m in ('1', '2', '3', '01', '02', '03'):
                for f in ('warbond_%d_%s', 'warbond_%02d_%s', 'super_warbond_%d_%s', 'super_warbond_%02d_%s'):
                    names.add(t + '_' + f % (n, m))
        for cb in EVENT_WORDS + tuple(WARBOND_ALIAS):
            for i in range(1, 5):
                names.add('%s_%s_%02d' % (t, cb, i))
                names.add('%s_warbond_%s_%d' % (t, cb, i))
                names.add('%s_super_warbond_%s_%d' % (t, cb, i))
        for s in stems:
            names.add('%s_%s_community' % (t, s))
    for s in stems:
        for i in range(0, 11):
            names.add('%s_cape_%02d' % (s, i))
        names.add(s + '_cape')
    c.E.product([pk], names)


def gen_kitids(c):
    """Kit ids / card ids (thin32, not in targets.tsv: probe with a kit-id target file and `hashprobe -thin`).
    Every named kit package also names its kit id
    (thin32 of the package stem: armor_super_warbond_08_1, battle_hardened_cape_01, federation_variant_01, 89 kits);
    superstore kits of warbonds 5-7 are <type>_super_warbond_<5|6|7>_<1|2> (set ids set_super_warbond_*), special
    capes are cape_special_<platform/event codename> = their localization core (cape_special_backgammon =
    Prosperous Green), cape_event_bfse; player card ids are thin32('banner_<cape kit core>') for every card
    (banner_warbond_5_1 .. banner_warbond_6_3 too, although those images are not card/banner_<core>).
    Kit localization cores: armorset_<catalog no.> (launch, numbers past 100), armorset_<folder> (1348e7c7 =
    armorset_trophy_hunter_medium), cape_<set stem>_01 (launch capes), or the package stem (tutorial_cape_01,
    deathtrooper_cape_01 = kit cape_04, cape_super_warbond_17_1)."""
    pk = 'packages/generated/armor_kits/'
    E = c.E
    for n in c.n64.values():
        if n.startswith(pk):
            E.line(n[len(pk):])
    for t in ('armor', 'helmet', 'cape'):
        for n in (5, 6, 7):
            for m in (1, 2, 3):
                E.line('%s_super_warbond_%d_%d' % (t, n, m))
    for k in c.kits:
        m = re.match(r'cape_(.+)$', k[2] or '')
        if m:
            E.line('banner_' + m.group(1))
    for n in (5, 6):
        for m in (1, 2, 3):
            E.line('banner_warbond_%d_%d' % (n, m))


TEX_SUF = ('_nac', '__array', '_array', '_cfd', '_pattern__array')
MASK_PRE = ('id_', 'pattern_mask_', 'patternmask_', 'pattern_')


def set_bases(s, extra=()):
    """Texture base names of a set folder: the folder,
    its stem without weight / _vN, every fusing of adjacent words (war_machine_heavy -> warmachine,
    battle_hardened -> battlehardened, super_warbond_13_1 -> superwarbond_13_1), the weight moved to the front
    (infantry_heavy -> heavyinfantry), armor_ / super_ prefixes and dropped warbond_ / armor_ (armor_warbond_09_02 ->
    warbond_09_02), and <base>_armor (exterminator_armor_helmet_nac)."""
    o = {s}
    for x in (s,) + tuple(extra):
        o.add(x)
        t = re.sub(r'_(light|medium|heavy)$', '', x)
        o.add(t)
        o.add(re.sub(r'_(v\d|variation|variant)$', '', x))
        m = re.match(r'(.*)_(light|medium|heavy)$', x)
        if m:
            o.add(m.group(2) + '_' + m.group(1))
            o.add(m.group(2) + m.group(1).replace('_', ''))
    for x in list(o):
        for p in ('armor_', 'super_'):
            o.add(p + x)
        for p in ('armor_', 'super_', 'warbond_', 'armor_super_', 'super_warbond_', 'armor_warbond_'):
            if x.startswith(p):
                o.add(x[len(p):])   # super_warbond_11_1 -> 11_1 (patternmask_11_1_helmet__array)
    for x in list(o):
        q = x.split('_')
        if 2 <= len(q) <= 5:
            for mask in range(1, 1 << (len(q) - 1)):
                r = q[0]
                for i in range(1, len(q)):
                    r += ('' if mask >> (i - 1) & 1 else '_') + q[i]
                o.add(r)
    for x in list(o):
        o.add(x + '_armor')
    return {x for x in o if x and not x.isdigit()}


def gen_set_textures(c):
    """Set textures named after a base other than the folder: <set>/textures/<base>_<part><suf>
    and <part>_<base><suf> (part first: warbond_sniper_1, warbond_16_1/2, warbond_driver_1, lunar_new_year_1,
    super_warbond_sniper_1 / spec_ops / trench_1 -> helmet_warbond_sniper_1_nac), bases = set_bases() of the folder
    and of the Maya scene / kit names (tex_bases; deathtrooper_medium inside chem_trooper_medium),
    parts = remainders of every named armor texture (helmet, armsarmor, legs_hips_armor, torso_kit, ...).
    Mask prefixes id_ / pattern_mask_ / patternmask_ / pattern_ and material-style m_<base>_<part> textures and
    materials. Reproduces 572 of 590 names of this kind on build 26568081 (misses: textures named after another
    set's base, e.g. chem_trooper_medium/textures/deathtrooper_medium_arms_nac, pattern_mask_standard_medium_*).
    ~30M candidates, ~2 min.
    Products are joined across sets (one first part over every set, so they run on the GPU and not as ~830 small
    host products); `pattern_` stripped from the part leaves like the other mask prefixes; the mask
    products also aim at the pattern subfolders seen in the index with pattern_mask_ (textures/pattern/
    pattern_mask_helmet__array, textures/patterns/pattern_mask_chem_trooper_alt_medium_helmet__array). `<part>_<base>` is one product per
    set (the set-dependent part is not first)."""
    sets = sorted(c.sets)
    bases = tex_bases(c)
    P = tex_parts(c)
    E = c.E
    Pu = ['_' + p for p in P]
    ARR = ('__array', '_array')
    F = {s: ROOT + s + '/textures/' for s in sets}
    # the mask folders: textures/ with every mask prefix, the pattern subfolders seen (not version_N, whose copies are
    # gen_texture_copies') with pattern_mask_ only, the one prefix named there
    MP = [(s, pre) for s in sets for pre in MASK_PRE] + \
        [(s, d + '/pattern_mask_') for s in sets for d in tex_subs(c) if not re.fullmatch(r'version_\d+', d)]
    # mask prefixes (pattern_mask_helmet__array, patternmask_jacket__array, pattern_leg_armor__array)
    E.product([F[s] + pre for s, pre in MP], P, ARR)
    # bare part (nuclear_commando_heavy/textures/armsarmor_nac), <part>_pattern
    E.product([F[s] for s in sets], P, ('', '_pattern'), TEX_SUF)
    E.product([F[s] + b for s in sets for b in bases[s]], Pu, TEX_SUF)        # <base>_<part>
    for s in sets:
        E.product([F[s]], P, ['_' + b for b in bases[s]], TEX_SUF)           # <part>_<base>
    # id / pattern masks: id_standard_medium_helmet_array, id_winterwarrior_legs_armor__array,
    # pattern_mask_standard_medium_arms_array, patternmask_vipercommando_torsoarmor__array
    E.product([F[s] + pre + b for s, pre in MP for b in bases[s]], Pu, ARR)
    # material-named textures and materials: m_nuclearcommando_helmet__array, m_vipercommando_shoulders_nac,
    # materials/m_shocktrooper_torso_armor, m_warbond_09_02_helmet, m_classic_armor_legsarmor_standard
    E.product([F[s] + 'm_' + b for s in sets for b in bases[s]], Pu, TEX_SUF)
    E.product([ROOT + s + '/materials/m_' + b for s in sets for b in bases[s]], Pu, ('', '_standard'))


def tex_subs(c):
    """Subfolders of <set>/textures/ seen in the index (pattern, patterns, version_2)."""
    if 'tex_subs' not in c.cache:
        c.cache['tex_subs'] = sorted({'/'.join(r[2:-1]) for r in c.rows
                                      if len(r) > 3 and r[1] == 'textures' and re.fullmatch(r'[a-z0-9_/]+', '/'.join(r[2:-1]))})
    return c.cache['tex_subs']


def tex_bases(c):
    """{set: set_bases() of the folder, of the Maya scene / kit names}. Cached on c.
    The scene / kit names come from two optional files that nothing in this repo writes (no extract step here reads
    every unit's node list); without them only the folder's own bases are used:
      work/hd2/fresh-data/allnode2.txt     one line per armor unit: `<node-2 thin32> <its name or ?> <..> <..>
                                           <set,set,...> | <node name,node name,...>` (the unit's scene node, the set
                                           folders it belongs to, the recovered names of its other nodes; 16-hex
                                           entries are skipped)
      work/hd2/set-textures/node_names.tsv `<kind>\\t<thin32>\\t<name>` (thin32 names of scene nodes; used only together
                                           with allnode2.txt)"""
    if 'tex_bases' in c.cache:
        return c.cache['tex_bases']
    sets = sorted(c.sets)
    extra = collections.defaultdict(set)
    n2f = os.path.join(WORK, 'fresh-data', 'allnode2.txt')
    if os.path.exists(n2f):
        for l in open(n2f, encoding='utf-8'):
            a, _, b = l.rstrip('\n').partition(' | ')
            f = a.split()
            for s in (f[4].split(',') if len(f) > 4 else []):
                if f[1] != '?':
                    extra[s].add(f[1])
                extra[s].update(k for k in b.split(',') if not re.fullmatch(r'[0-9a-f]{16}', k))
    # Maya scene names (unit node 2, thin32) with a recovered name: classic_light (classic_armor),
    # deathtrooper_v2 (armor_warbond_09_02), exterminator_armor, nuclear_commando, trophy_hunter, superwarbond_13_1
    scn = os.path.join(WORK, 'set-textures', 'node_names.tsv')
    if os.path.exists(scn) and os.path.exists(n2f):
        nn = {}
        for l in open(scn, encoding='utf-8'):
            p = l.rstrip('\n').split('\t')
            if len(p) >= 3:
                nn[p[1]] = p[2]
        for l in open(n2f, encoding='utf-8'):
            f = l.split(' | ')[0].split()
            if len(f) > 4 and f[0] in nn:
                for s in f[4].split(','):
                    extra[s].add(nn[f[0]])
    # sorted lists, not sets: the products below iterate them, and set order changes with the hash seed
    c.cache['tex_bases'] = {s: sorted(set_bases(s, tuple(sorted(extra.get(s, ()))))) for s in sets}
    return c.cache['tex_bases']


TEX_PRE_RE = r'^(id_|pattern_mask_|patternmask_|pattern_|m_)'   # = MASK_PRE + m_ (pattern_mask_ tried before pattern_)
TEX_END_RE = r'(_pattern__array|__array|_array|_nac|_cfd|_skin)$'


def tex_core(c, s, leaf):
    """A named armor texture leaf minus suffix, mask / m_ prefix and the longest set base (front or back)."""
    b = re.sub(TEX_END_RE, '', leaf)
    b = re.sub(TEX_PRE_RE, '', b)
    for v in sorted(tex_bases(c).get(s, {s}), key=len, reverse=True):
        if b.startswith(v + '_'):
            return b[len(v) + 1:], True
        if b.endswith('_' + v):
            return b[:-len(v) - 1], True
    return b, False


def tex_parts(c):
    """Parts of the named armor textures (remainder after tex_core) seen at least twice. Cached on c."""
    if 'tex_parts' not in c.cache:
        parts = collections.Counter()
        for r in c.rows:
            if 'textures' in r[1:-1]:
                parts[tex_core(c, r[0], r[-1])[0]] += 1
        c.cache['tex_parts'] = sorted(p for p, k in parts.items()
                                      if k >= 2 and re.fullmatch(r'[a-z0-9_]+', p) and len(p) < 32)
    return c.cache['tex_parts']


# gen_kitids is not run in the rounds: it emits bare thin32 kit-id strings, but mine_strings
# writes no kit-id targets, so the loop could never match them (open kit ids: ac0adecd, a03e6352, da9ebb65,
# fe3437e9). Run it by name (`armor.py gen kitids | hashprobe -thin` with a kit-id target file) when needed.
RULES = {'pieces': gen_pieces, 'sets': gen_sets, 'capes': gen_capes, 'packages': gen_packages,
         'set_textures': gen_set_textures}
EXTRA_RULES = {'kitids': gen_kitids}


def gen_cape_gradients(c):
    """Cape gradients: capes/textures/cape_gradient_<core>, core = cape kit codename
    without cape_ / cape_warbond_ (cape_warbond_nacho_1 -> cape_gradient_nacho_1, cape_special_equality_on_sea ->
    cape_gradient_special_equality_on_sea; older: cape_gradient_helghast, cape_gradient_01, cape_warbond_17_2_gradient)."""
    for k in c.kits:
        if k[0] != 'Cape' or not k[2]:
            continue
        core = re.sub(r'^cape_', '', k[2])
        for x in sorted({core, re.sub(r'^(super_)?warbond_', '', core)}):
            c.E.line(CAPES + 'cape_gradient_' + x)
            c.E.line(CAPES + 'cape_' + x + '_gradient')


RULES['cape_gradients'] = gen_cape_gradients


def cape_names(c):
    """Cape name stems: cape kit names and every leaf named in a capes subfolder (minus _idxa and colour tails), with
    the spellings the capes folders mix: cape_X_NN <-> X_cape_NN <-> X_NN (cape_strips/mechpilot_cape_01 =
    material_strips/mechpilot_01), cape_X <-> X_cape (democracy_cape), _N <-> _0N, warbond codename <-> number."""
    seen = collections.defaultdict(set)   # capes subfolder -> leaves
    for nm in c.n64.values():
        if nm.startswith(CAPE_ROOT):
            d, _, lf = nm[len(CAPE_ROOT):].rpartition('/')
            if d:
                seen[d].add(lf)
    # colour tails: a leaf that is another leaf of the folder + _<word> (cape_warbond_sniper_1_desert)
    tails = set()
    for d, L in seen.items():
        for lf in L:
            m = re.match(r'(.+)(_[a-z]+)$', lf)
            if m and m.group(1) in L:
                tails.add(m.group(2))
    tails.discard('_idxa')
    base = {k[2] for k in c.kits if k[0] == 'Cape' and k[2]}
    for d, L in seen.items():
        if 'strip' in d or 'alpha' in d:
            for lf in L:
                lf = re.sub(r'_idxa$', '', lf)
                for t in tails:
                    if lf.endswith(t):
                        lf = lf[:-len(t)]
                base.add(lf)
    rev = {v: k for k, v in WARBOND_ALIAS.items()}
    names = set(base)
    for _ in range(2):
        for n in list(names):
            m = re.match(r'cape_(.+?)_(\d+)$', n)
            if m:
                names |= {'%s_cape_%s' % m.groups(), '%s_%s' % m.groups()}
            m = re.match(r'(.+?)_cape_(\d+)$', n)
            if m:
                names |= {'cape_%s_%s' % m.groups(), '%s_%s' % m.groups()}
            m = re.match(r'([a-z][a-z_]*?)_(\d+)$', n)
            if m and 'cape' not in n:
                names |= {'%s_cape_%s' % m.groups(), 'cape_%s_%s' % m.groups()}
            m = re.match(r'cape_([a-z_]+)$', n)
            if m:
                names.add(m.group(1) + '_cape')
            m = re.match(r'([a-z_]+)_cape$', n)
            if m:
                names.add('cape_' + m.group(1))
            m = re.match(r'(.*\D)(\d+)$', n)
            if m:
                names |= {m.group(1) + str(int(m.group(2))), m.group(1) + '%02d' % int(m.group(2))}
            m = re.match(r'(cape_(?:super_)?warbond_)([a-z_]+?|\d+)_(\d+)$', n)
            if m:
                a = WARBOND_ALIAS.get(m.group(2)) or rev.get(m.group(2))
                if a:
                    names.add(m.group(1) + a + '_' + m.group(3))
    return names, seen, tails


def gen_cape_folders(c):
    """Cape LUTs / id maps in their own capes subfolders: capes/cape_strips/<name> (cape_lut,
    112 named), capes/material_strips/<name>[_<colour>] (material_lut, 121), capes/id_alpha_maps/<name>[_idxa]
    (decal_scalar_fields, 118). Folders, colour tails and the _idxa tail are learned from the index; names from
    cape_names(). Targets: the open cape LUTs and id maps (cape_admiral_01, combat_engineer_cape_01, 2 unnamed kits)."""
    names, seen, tails = cape_names(c)
    sd = sorted(CAPE_ROOT + d + '/' for d in seen if 'strip' in d)
    ad = sorted(CAPE_ROOT + d + '/' for d in seen if 'alpha' in d)
    c.E.product(sd, sorted(names), [''] + sorted(tails))
    c.E.product(ad, sorted(names), ('', '_idxa'))


RULES['cape_folders'] = gen_cape_folders


def gen_pattern_luts(c):
    """Set-specific pattern LUTs: pattern_library/mat_lut_pattern_helldiver_<colour>_<x>,
    x = fused set stem or a second colour (helmet_warbond_6_1 -> ..._helldiver_beige_vipercommando; a 3x1 LUT
    ..._helldiver_beige_clay). Colours are the named pattern words; stems = set folders without weight, fused."""
    root = 'content/art_shared/textures/customization/pattern_library/mat_lut_pattern_'
    cols = ('beige black blue brown clay cream dark grey gray green khaki olive orange red tan white yellow sand '
            'navy gold silver chrome rust bone ivory charcoal steel camo desert jungle arctic urban').split()
    stems = set()
    for s in c.sets:
        b = re.sub(r'_(light|medium|heavy)', '', s)
        stems |= {b, b.replace('_', ''), re.sub(r'_v\d+$', '', b).replace('_', '')}
    c.E.product([root + p + a for p in ('', 'helldiver_') for a in cols],
                [('_' + x if x else '') for x in sorted(stems) + cols + ['']], ('', '_01', '_02', '_dark', '_v2'))


RULES['pattern_luts'] = gen_pattern_luts


SET_TEX2_PARTS = ('bracers', 'bracer', 'kneearmor', 'knee_armor', 'kneepads', 'scarf', 'torn', 'eyegear', 'goggles',
                  'legs_undergament', 'torso_undergament', 'legs_undergarmet', 'torso_undergarmet', 'undergament',
                  'undergarmet', 'armor_legs_undergament', 'armor_torso_undergament', 'hood', 'belt', 'pouches',
                  'ghillie_kit', 'ghillie', 'ghillie_suit')


def gen_set_textures2(c):
    """One-off part words and artist typos that the learned part vocabulary lacks (solved with gpusolve, the middle
    of the leaf unknown): armor_warbond_10_02/textures/warbond_10_02_bracers_nac (slot m_warbond_10_02_bracers),
    military_generic_light/textures/militarygeneric_kneearmor_nac, viper_commando_medium_v2/textures/
    viper_commando_v2_scarf_nac, viper_commando_medium_v2/textures/
    vipercommando_ghillie_kit_nac, viper_commando_medium_v2/materials/eyegear, flametrooper/textures/
    flametrooper_armor_legs_undergament_nac (slot m_flametrooper_legs_undergament), military_generic_light/materials/
    legs_undergarmet + torso_undergarmet. These words x every set base (set_bases) x prefixes x suffixes, and as bare
    materials / m_ materials. ~1M candidates. Base-first products are joined across sets (GPU); the part-first
    ones are one per set."""
    E = c.E
    Pu = ['_' + p for p in SET_TEX2_PARTS]
    ARR = ('__array', '_array')
    sets = sorted(c.sets)
    BS = {s: sorted(set_bases(s) | {re.sub(r'_(variant|variation|alt|v\d)(?=_|$)', '', s),
                                   re.sub(r'_(light|medium|heavy)(?=_)', '', s)}) for s in sets}
    TXP = ('',) + MASK_PRE + ('m_',)
    E.product([ROOT + s + d for s in sets for d in ('/materials/', '/materials/m_')], SET_TEX2_PARTS,
              ('', '_standard', '_mat'))
    E.product([ROOT + s + '/textures/' + b for s in sets for b in BS[s]], Pu, TEX_SUF)              # <base>_<part>
    E.product([ROOT + s + '/textures/' + pre + b for s in sets for pre in TXP[1:] for b in BS[s]], Pu, ARR)
    E.product([ROOT + s + '/materials/m_' + b for s in sets for b in BS[s]], Pu, ('', '_standard'))
    for s in sets:   # <part>_<base>
        bu = ['_' + b for b in BS[s]]
        E.product([ROOT + s + '/textures/'], SET_TEX2_PARTS, bu, TEX_SUF)
        E.product([ROOT + s + '/textures/' + pre for pre in TXP[1:]], SET_TEX2_PARTS, bu, ARR)


RULES['set_textures2'] = gen_set_textures2

SET_TEX_RETOOL_TAGS = ('retool_', 'armor_retool_', 'variation_retool_', 'variant_retool_')
SET_TEX_RETOOL_PARTS = ('helmet', 'shoulder', 'shoulders', 'torso', 'torso_armor', 'legs', 'legs_armor', 'arms', 'arm',
                        'pants', 'jacket', 'body', 'kits', 'hips_legs_armor', 'legs_hips', 'forearms', 'undergarment')


def gen_set_retool(c):
    """Variant / reskin kits named with a RETOOL tag, a reordered folder stem or STORE for warbond (solved with
    gpusolve from the parent folder's stem):
      battle_master_jungle_heavy/textures/battle_master_jungle_heavy_armor_retool_helmet_nac (+ _shoulder),
      infiltrator_light_variation/textures/infiltrator_variation_retool_helmet_nac (+ _shoulder),
      generic_military_medic/textures/military_generic_medic_helmet_nac (+ _shoulders; folder words reordered),
      super_warbond_10_1/textures/super_store_10_01_helmet_nac (warbond -> store, zero-padded),
      super_warbond_13_1/textures/superwarbond_13_1_hips_legs_armor_nac.
    Bases: folder, weight / variant dropped, word permutations (<= 4 words), warbond->store with padded numbers,
    set_bases(); x retool tags x parts x mask prefixes x suffixes. Also: tag after the part (_alt / _retool / _v2)
    with the set bases and 'veteran' (federation_variant_medium/textures/veteran_helmet_alt__array)."""
    import itertools
    BS = {}
    for s in sorted(c.sets):
        st = re.sub(r'_(light|medium|heavy)', '', s)
        st2 = re.sub(r'_(variant|variation|v\d|alt)', '', st)
        bs = set(set_bases(s))
        for x in {s, st, st2}:
            w = x.split('_')
            if len(w) <= 4:
                for p in itertools.permutations(w):
                    bs.add('_'.join(p))
            bs.add(x.replace('warbond', 'store'))
            m = re.match(r'(.*?)(\d+)_(\d+)$', x)
            if m:
                for a in {m.group(2), m.group(2).zfill(2)}:
                    for b in {m.group(3), m.group(3).zfill(2)}:
                        for pre in {m.group(1), m.group(1).replace('warbond', 'store')}:
                            bs.add(pre + a + '_' + b)
        bs |= {b + '_armor' for b in list(bs)}
        BS[s] = sorted(bs)
    # one product per shape across all sets (first part = folder + prefix + base), so they run on the GPU
    sets = sorted(BS)
    tags = ['_' + t for t in ('',) + SET_TEX_RETOOL_TAGS]
    c.E.product([ROOT + s + '/textures/' + pre + b for s in sets for pre in ('',) + MASK_PRE for b in BS[s]], tags,
                SET_TEX_RETOOL_PARTS, ('_nac', '__array', '_array'))
    # battle_master_variation/materials/m_battle_master_variation_retool_helmet_standard
    c.E.product([ROOT + s + d + b for s in sets for d in ('/materials/m_', '/materials/') for b in BS[s]], tags,
                SET_TEX_RETOOL_PARTS, ('', '_standard'))
    # tag AFTER the part, and the parent set's Maya / material word as base:
    # federation_variant_medium/textures/veteran_helmet_alt__array (federation_medium has m_veteran_* textures)
    c.E.product([ROOT + s + '/textures/' + pre + (b + '_' if b else '') for s in sets
                 for pre in ('',) + MASK_PRE + ('m_',) for b in sorted(set(BS[s]) | {'veteran', ''})],
                SET_TEX_RETOOL_PARTS, ['_' + t2 for t2 in ('alt', 'alt_01', 'alt2', 'retool', 'reskin', 'v2', 'variant')],
                ('_nac', '__array', '_array', '_cfd'))


RULES['set_retool'] = gen_set_retool

# internal codenames that differ from the folder (hand entries, from a dictionary x gpuprod search)
SET_ALIASES = {'dune_strider_medium': ('dune_walker', 'dunewalker'), 'dune_strider_variant_medium': ('dune_walker', 'dunewalker'),
               'federation_variant_medium': ('veteran',), 'experimental_medium': ('experimentalsuit',),
               'experimental_variant_medium': ('experimentalsuit',), 'armor_warbond_10_01': ('experimentalsuit',)}


def set_aliases(c):
    """{set: codenames unlike the folder}, learned from the index: a named texture of
    <set>/textures/ whose leaf starts with no set base gives its leading words before a known part
    (dunewalker_shoulder_nac -> dunewalker, dune_walker_shoulder_02__array -> dune_walker, veteran_helmet_alt__array ->
    veteran); an alias needs two such leaves in the set, or one leaf plus a hand entry of SET_ALIASES. A hand entry is
    kept while a named texture / material of its set still starts with it. Cached on c."""
    if 'aliases' in c.cache:
        return c.cache['aliases']
    P = set(tex_parts(c))
    seen = collections.defaultdict(collections.Counter)
    for r in c.rows:
        if 'textures' not in r[1:-1]:
            continue
        b, based = tex_core(c, r[0], r[-1])
        if based:
            continue
        b = re.sub(r'_(\d+|l|r|alt|alt_\d+|v\d)$', '', b)
        best = None
        for p in P:
            if b.endswith('_' + p) and (best is None or len(p) > len(best)):
                best = p
        if best is None:
            continue
        a = b[:-len(best) - 1].strip('_')   # dunewalker__torso: the doubled underscore is a typo, not a word
        if re.fullmatch(r'[a-z][a-z0-9_]*', a) and len(a) <= 30 and a not in P and not a.isdigit():
            seen[r[0]][a] += 1
    out = collections.defaultdict(set)
    for s, cnt in seen.items():
        for a, k in cnt.items():
            if k >= 2 or a in SET_ALIASES.get(s, ()):
                out[s].add(a)
    for s, al in SET_ALIASES.items():   # hand entries still supported by a named texture / material of the set
        for a in al:
            if any(r[0] == s and r[1] in ('textures', 'materials') and re.sub(TEX_PRE_RE, '', r[-1]).startswith(a + '_')
                   for r in c.rows):
                out[s].add(a)
    c.cache['aliases'] = {s: tuple(sorted(v)) for s, v in out.items()}
    return c.cache['aliases']


def gen_set_aliases(c):
    """Set textures named after a codename unlike the folder: dune_strider_medium/textures/dune_walker_shoulder_02__array,
    dunewalker_shoulder_nac, dunewalker_torso__array, dunewalker_armarmor_nac, dunewalker_torsounder_nac,
    dunewalker_legsundergarment_nac; experimental_medium/textures/experimentalsuit_torsoarmor_nac (+ helmet,
    shoulders, armsarmor, legsarmor, legsundergarment, torsoundergarment);
    federation_variant_medium/textures/veteran_helmet_alt__array.
    Alias x parts x _NN / _l / _r / _alt tags x prefixes x suffixes, plus materials."""
    parts = SET_TEX_RETOOL_PARTS + ('arm', 'leg', 'leg_armor', 'hood', 'kit', 'scarf', 'belt', 'hips', 'cape', 'vest',
                                    'armarmor', 'legsarmor', 'torsoarmor', 'torsounder', 'legsundergarment',
                                    'torsoundergarment', 'shoulderarmor')
    tags = ('',) + tuple('_%02d' % i for i in range(10)) + tuple('_%d' % i for i in range(10)) + \
        ('_l', '_r', '_alt', '_alt_01', '_v2', '_variant')
    pu = ['_' + p for p in parts]
    A = set_aliases(c)   # learned from the index; one product per shape across all sets
    c.E.product([ROOT + s + '/textures/' + pre + a for s in sorted(A) for pre in ('',) + MASK_PRE + ('m_',) for a in A[s]],
                pu, tags, ('_nac', '__array', '_array', '_cfd'))
    c.E.product([ROOT + s + '/materials/m_' + a for s in sorted(A) for a in A[s]], pu, tags, ('', '_standard'))


RULES['set_aliases'] = gen_set_aliases


def strip_index(c):
    """The armor colour strips (material LUTs) named so far, learned from the index.
    A strip name is <owner>/<strip dir>/<leaf>: owner = set folder (or set/kits, modular_kits/<x>_kits), strip dir =
    from the first folder with 'strip' in it (material_strips[/<sub>], community_material_strips, strips).
    -> dict: owners, dirs (strip dirs of plain set folders, Counter), parts (leaf minus m_ / _standard / base, seen
    >= 2), leaves (every strip leaf), kit_leaves (strip / material leaves with 'kit', +- m_ / _standard),
    mats {set: material leaves}, bases {owner: set_bases + aliases}, strips [(owner, dir, leaf)]. Cached on c."""
    if 'strips' in c.cache:
        return c.cache['strips']
    A = set_aliases(c)
    strips, mats = [], collections.defaultdict(set)
    for r in c.rows:
        if len(r) >= 3 and r[-2] == 'materials':
            mats[r[0]].add(r[-1])
        i = next((k for k in range(1, len(r) - 1) if 'strip' in r[k]), None)
        if i is not None:
            strips.append(('/'.join(r[:i]), '/'.join(r[i:-1]), r[-1]))
    owners = set(c.sets) | {o for o, d, lf in strips}
    bases = {}
    for o in owners:
        b = set_bases(o.split('/')[0], A.get(o.split('/')[0], ()))
        if '/' in o:
            b |= set_bases(o.split('/')[-1])
        bases[o] = b
    dirs = collections.Counter(d for o, d, lf in strips if '/' not in o)

    def sub_bases(d):   # material_strips/black_standard -> black_standard (black_standard_torso)
        v = d.split('/', 1)[1] if '/' in d else ''
        return {v.split('/')[0], v.replace('/', '_')} - {''}

    def core(o, d, leaf):
        x = re.sub(r'_standard$', '', leaf[2:] if leaf.startswith('m_') else leaf)
        for b in sorted(bases[o] | sub_bases(d), key=len, reverse=True):
            if x.startswith(b + '_'):
                return x[len(b) + 1:]
        return x
    parts = collections.Counter(core(o, d, lf) for o, d, lf in strips)
    P = sorted(p for p, k in parts.items() if k >= 2 and re.fullmatch(r'[a-z0-9_]+', p) and len(p) < 40)
    leaves = sorted({lf for o, d, lf in strips})
    kl = {lf for o, d, lf in strips if 'kit' in lf or o.startswith('modular_kits')}
    kl |= {lf for s in mats for lf in mats[s] if 'kit' in lf}
    for lf in list(kl):
        x = lf[2:] if lf.startswith('m_') else lf
        x = re.sub(r'_standard$', '', x)
        kl |= {x, x + '_standard', 'm_' + x, 'm_' + x + '_standard'}
    c.cache['strips'] = dict(owners=sorted(owners), dirs=dirs, parts=P, leaves=leaves, kit_leaves=sorted(kl),
                             mats=mats, bases=bases, strips=strips, sub_bases=sub_bases)
    return c.cache['strips']


def gen_material_strips(c):
    """Armor colour strips (material LUTs). Every input is learned
    from the index by strip_index():
      part 1: <owner>/<strip dir>/[m_][<base>_]<part>[_standard], strip dir = every strip dir seen under a set folder
              (material_strips, material_strips/standard, /black_standard, /black_veteran, /helmet_variations,
              /arctic, community_material_strips, ...), base = set_bases + learned aliases + the subfolder name
              (material_strips/black_standard/black_standard_torso), part = strip parts seen >= 2;
              and the set's own material leaves (m_juggernaut_medium_shoulders -> m_juggernaut_medium_shoulders_standard,
              minus m_, + _standard);
      part 2: borrowed leaves: every named strip leaf in every owner x strip dir
              (warbond_14_1/material_strips/m_exterminator_medium_arms_standard);
      kits:   <owner>/<strip dir>/kits/ and <owner>/kits/<strip dir>/ x kit strip leaves
              (combat_medic_fire_heavy/material_strips/standard/kits/m_medic_kits_standard,
              ammo_support_drone_light/kits/material_strips/ammo_support_drone_light_torso_kit).
    Holdout: part 1 rebuilds ~95% of the named strips. ~60M candidates, one GPU product per form."""
    S = strip_index(c)
    E = c.E
    owners, dirs = S['owners'], sorted(S['dirs'])
    OD = [(o, d) for o in owners for d in dirs]
    E.product([ROOT + o + '/' + d + '/' + pre + (b + '_' if b else '') for o, d in OD for pre in ('', 'm_')
               for b in sorted(S['bases'][o] | S['sub_bases'](d) | {''})], S['parts'], ('', '_standard'))
    for o, d in OD:   # the set's own material leaves (lines: per set, flushed in 500k chunks)
        M = S['mats'].get(o, ())
        lv = set(M) | {m[2:] for m in M if m.startswith('m_')}
        lv |= {x + '_standard' for x in list(lv) if not x.endswith('_standard')}
        for lf in sorted(lv):
            E.line(ROOT + o + '/' + d + '/' + lf)
    E.product([ROOT + o + '/' + d + '/' for o, d in OD], S['leaves'])
    kd = [ROOT + o + '/' + d + '/kits/' for o, d in OD if not d.endswith('/kits')]
    kd += [ROOT + o + '/kits/' + d + '/' for o, d in OD if '/' not in o]
    E.product(kd, S['kit_leaves'])


RULES['material_strips'] = gen_material_strips


def gen_texture_copies(c):
    """Copies in the textures subfolders and version_2 materials:
    <set>/textures/<sub>/<every named armor texture leaf>, sub = the textures subfolders seen (version_2, pattern,
    patterns: exterminator_medium/textures/version_2/exterminator_armor_torso_nac), and
    <set>/materials/<material leaf minus _standard>_<version sub>_standard
    (exterminator_medium/materials/m_exterminator_medium_torso_version_2_standard). < 1M candidates."""
    subs = tex_subs(c)
    leaves = sorted({r[-1] for r in c.rows if 'textures' in r[1:-1]})
    c.E.product([ROOT + s + '/textures/' + d + '/' for s in sorted(c.sets) for d in subs], leaves)
    vs = [d for d in subs if re.fullmatch(r'version_\d+', d)]
    if vs:
        mats = sorted({ROOT + r[0] + '/materials/' + re.sub(r'_standard$', '', r[-1]) + '_' for r in c.rows
                       if len(r) == 3 and r[1] == 'materials' and '_version_' not in r[-1]})
        c.E.product(mats, vs, ('_standard', ''))


RULES['texture_copies'] = gen_texture_copies


def gen(E=None, which=None):
    """Run the rules (all, or the names in `which`) into E: Emit() = text lines on stdout (created and closed here when
    E is not given), Emit(path) = products for `namehash batch`."""
    own = E is None
    if own:
        E = Emit()
    c = Ctx(E)
    for k, f in list(RULES.items()) + [(k, f) for k, f in EXTRA_RULES.items() if which and k in which]:
        if which and k not in which:
            continue
        f(c)
    if own:
        E.close()


def gen_batch(path, which=None):
    """The same candidates as `gen`, written as products (folders x bases x parts x suffixes) for `namehash batch`."""
    E = Emit(path)
    gen(E, which)
    E.close()


# ------------------------------------------------------------------------------------------------ big
def big():
    pdir = os.path.join(WORK, 'patterns', 'armor_big')
    os.makedirs(pdir, exist_ok=True)
    toks = []
    if os.path.exists(TOKENS):
        for l in open(TOKENS, encoding='utf-8', errors='ignore'):
            t = l.strip().split('\t')[0]
            if re.fullmatch(r'[a-z]+', t):
                toks.append(t)
            if len(toks) >= 30000:
                break

    def part(name, lines):
        p = os.path.join(pdir, name)
        with open(p, 'w', encoding='utf-8', newline='\n') as o:
            o.write('\n'.join(x if x else '<empty>' for x in lines) + '\n')
        return p
    # the first part is split across workers: put the long list first, the root is folded into it
    w1 = part('sets_w1.txt', [ROOT + t + '_' for t in toks])
    w2 = part('sets_w2.txt', toks)
    wt = part('sets_wt.txt', list(WEIGHTS) + [''])
    lf = part('sets_leaf.txt', ['/torso_male', '/helmet'])
    exe = paths.NAMEHASH
    tg = paths.TARGETS
    print('%s product %s %s 8 %s %s %s %s' % (exe, tg, os.path.join(pdir, 'hits_sets2w.tsv'), w1, w2, wt, lf))
    # set discovery with strip probes: SET_PROBES are unit leaves, but five named set folders
    # hold no unit (community_medium, community_patch_medium, medic_variant_medium, dune_strider_variant_medium,
    # modular_kits) and the kits with no strip named borrow every unit. Probe gen_sets' folder forms with the strip
    # paths shared by many sets (material_strips/black_standard/black_standard_torso in 38 sets, .../standard/helmet).
    # ~1e8-2e8 candidates: a big job (GPU), not a gen stream.
    c = Ctx()
    S = strip_index(c)
    own = collections.defaultdict(set)
    for o, d, lf in S['strips']:
        if '/' not in o:
            own[d + '/' + lf].add(o)
    probes = sorted('/' + p for p, s in own.items() if len(s) >= STRIP_PROBE_MIN)
    forms, single = set_forms(c)
    pr = part('strip_sets_probe.txt', probes)
    for i, f in enumerate(forms):
        ps = [part('strip_sets_f%d_p0.txt' % i, [ROOT + x for x in f[0]])]
        ps += [part('strip_sets_f%d_p%d.txt' % (i, k), list(f[k])) for k in range(1, len(f))] + [pr]
        n = len(probes)
        for x in f:
            n *= len(x)
        print('# armor_strip_sets_f%d: set folder form %d x %d strip probes = %d candidates' % (i, i, len(probes), n))
        print('%s product %s %s 8 %s' % (exe, tg, os.path.join(pdir, 'hits_strip_sets_f%d.tsv' % i), ' '.join(ps)))
    ps = part('strip_sets_single.txt', sorted(ROOT + x for x in single))
    print('# armor_strip_sets_single: %d warbond / codename folders x %d strip probes' % (len(single), len(probes)))
    print('%s product %s %s 8 %s %s' % (exe, tg, os.path.join(pdir, 'hits_strip_sets_single.tsv'), ps, pr))


STRIP_PROBE_MIN = 10   # big(): a strip path is a set-discovery probe when this many set folders hold it


if __name__ == '__main__':
    a = sys.argv[1] if len(sys.argv) > 1 else 'gen'
    if a == 'extract':
        extract()
    elif a == 'gen':
        gen(which=set(sys.argv[2:]) or None)
    elif a == 'gen-batch' and len(sys.argv) > 2:
        gen_batch(sys.argv[2], set(sys.argv[3:]) or None)
    elif a == 'big':
        big()
    else:
        sys.exit(__doc__)
