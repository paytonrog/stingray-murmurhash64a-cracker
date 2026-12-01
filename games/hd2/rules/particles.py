#!/usr/bin/env python3
"""Name rules for particle effects (content/effects/...).

  python particles.py extract   # data library owners of every particle/prefab/entity hash -> context/particles/
  python particles.py gen       # candidates on stdout (current known names read fresh) -> | hashprobe
  python particles.py gen-batch <file>   # the same candidates as products for `namehash batch` (gpuloop uses this)
  python particles.py big       # write part files for the product tool and print the commands

Context (extract, run once on build 26568081 when owners.tsv is missing): the decoded data library (record cache,
record id -> flattened fields) linked 1,209 of the then 2,905 unnamed particle effects to a named owner: entity components (EffectReference.effects[].effect.particle_effect,
Health on_dead/on_death effects, Gore gib/dismemberment particles, ProjectileWeapon.muzzle_flash, casing ejection,
SprayWeapon/BeamWeapon/WeaponCharge muzzle effects, ...) and the explosion / projectile / beam / arc / status
records (particle_effect_path, particle_thruster_effect_path, particle_trail_effect_path,
disintegration/dissipate_particle_effect_path, beam_effect_path, explosion_effect_path). Written as
context/particles/owners.tsv (hash, type, record, field) and vocab.txt (record names and string values, snake_case).

Scheme found on build 26568081:
  content/effects/<faction or env>/<category>[/<sub>]/<descriptive leaf>[_fallback]
    fac_helldivers/weapon/{projectiles,support_weapons,primary_weapons,sidearm_weapons,throwables,casings}
    fac_helldivers/{stratagems,hellpod}, fac_helldivers/equipment/{backpacks[/<backpack>],melee_weapons}
    fac_cyborgs/{weapon,gore}, fac_illuminate/{weapon[/beams],abilities,vehicles}, env_illuminate/{props,structures},
    env_shared/{destruction,smoke,fire,sparks,ambient,weather}, objectives/obj_<faction>/[<objective>/]
  Leaves are descriptive, not owner names: tracer_large, grenade_85mm_he_explosion, backblast_medium, plasma_medium_
  dissipate, cyborg_huge_explosion, illuminate_explosion_large, beam_tripod_eye. Many have a <leaf>_fallback twin.
  Owner names give the vocabulary (stim_pistol_muzzle, energy_weapon_shark_muzzle, jumppack_thruster,
  cricket_pistol_explosion) and the folder mirrors the owner's content folder for entity effects
  (objectives/obj_common/oil_pump/oil_pump -> effects/objectives/obj_common/oil_pump/).

Rules (extract also writes context/particles/refs.tsv: 8-byte scan of dumped particles/prefabs for unit/particle
hashes):
  FALLBACK particle -> particle reference: child = <parent>_fallback (24 of 25 named pairs), and the reverse.
  UNITREF  unnamed effect -> named unit it references (debris, spawned meshes): mirrored + env_*/destruction folders
          x runs of the unit leaf x destruction_ / _destruction / _debris ... (opened env_cyborg/destruction).
  DESTRUCT env_*/destruction x [destruction_] x every known unit leaf x tails (destruction_cy_bunker_01). 37 hits.
          (Not the numeric content/audio/<id> leaves.) OWNER / UNITREF / RECORD / HOT / SIB / EFFID / MUZZLE skip the
          surface_effects and camera_shake folders (spray()).
  DLUNIT  raw data library (extract decodes destruction / unit effect / animation trigger / surface / hit / weather
          files; 2,153 of 2,700 unnamed effects are referenced there): effect -> unit -> <root>/destruction and
          mirrored folders x [destruction_] x unit-leaf runs x suffixes x _NN. Seeded env_bugs/destruction,
          env_shared_arctic/destruction, planet_*/destruction (22 new on the first run).
  MUZZLE  weapon folders x weapon/vehicle leaf runs x _muzzleflash / _charge_up / muzzleflash_<x>
          (laser_rifle_muzzleflash, muzzleflash_heavy_mg, railgun_charge_up). 40 hits (8.7M), +5 in gen.
  MUZZLEATT muzzleflash_<class>_<attachment / codename word>[_NN] (muzzleflash_standard_naked_01,
          muzzleflash_laser_hotshot_01..04, muzzleflash_cyborg_rpg); ~2.1M.
  TRACER  fac_helldivers/weapon/{projectiles,primary_weapons,...} x tracer_[<size>_]<owner tokens,
          any 1-3 in order, not only runs>[_<size>] and <owner stem>_muzzle_heat / _ap_explosion: tracer_marksman_shark_
          small (marksman_rifle_shark), tracer_medium_smart_pistol, tracer_huge_ap, laser_rifle_muzzle_heat. ~1M.
  OWNER  per owner entity of an unnamed effect: mirrored folders (content/effects/<owner dir>, its parents, and
          fac_x/weapon/<category>) x stems (contiguous token runs of the owner's leaf and folder) x effect words
          ('' / _word / word_) x tails ('', _01, _fallback).
  RECORD  explosion / projectile / beam / arc / status record names (snake_case, e.g. Grenade_85mm_HE ->
          grenade_85mm_he) and their tails, in every hot folder, x suffixes.
  HOT     every folder with a named effect x every known effect leaf and its stems x the top effect-leaf suffix tokens
          (recombination: a word seen in one folder tried in all).
  SIB     folder siblings (faction and category swapped: fac_cyborgs/weapon -> fac_illuminate/weapon, ...)
          x every known effect leaf (+ _fallback).
Big searches (`big`, product tool): A sibling folders x leaves x 600 suffix tokens (13G, 1m30), B hot folders x
token pairs x tails (5.8G), C sibling folders x 1000 x 1000 token pairs (3.9G). First runs: 43 + 74 + 66 + 68 hits
(rounds overlap), D gore folders x 3 gore/enemy words x tails (2.7G, 10 hits), E bug faction content/effects/fac_bug/
(singular; fac_bugs has nothing) x 3 words of bug enemy names + effect words (31 + 32 hits). MUZZLE also reads
context/particles/codenames.txt (ability / audio / loadout strings of the entity records: lat_oneshot, grenadier).
S SURFACE folder search (surface_effects/F/F_ x surface x variant, F = 1-3 impact / folder / size / vehicle tokens,
~2.6e8). Hit effects (134, generated_hit_effect_settings) are still unplaced: no folder found.
Full `gen` on build 26568081: ~291M candidates per round, ~8 s (counted with a stub Emit); 1,554 of 3,062 particle
effects are named (50.7%).
  SURFACE content/effects/surface_effects/<F>/<F>_<surface>[_<variant>][_fallback] from
          generated_surface_effect_settings (impact type names x material types, fused forms like snowdeep) and the
          named surface leaves; DLUNIT rebuilds its unit links from dl/*.json every round (the current unit names).
  NUMSIB every named effect leaf with a number token -> that token swept 0..120 (and
  _NN), +/- _thick/_thin/_fallback: flamethrower_fire_18 -> _18_thick, _25_thick, _35_thick; dynamite_flash_5_sec
  -> _15_sec, _60_sec (seeds found by gpusolve over owner stems x effect words). ~0.3M.
  WEATHER weather camera effects: <root>/weather/weather_<w>[_<intensity>][_NN][_<variant>],
          env_shared/ambient/ambient_<w>[_<w2>[_<w3>]]_NN (weather_rain_light_01, weather_rain_heavy_01_acid). ~0.7M.
More context: packages (snapshot package files list their
particles: packages/content/{bugs,cyborgs,illuminate} hold the faction's effects, effects_<faction> its hit effects,
generated/enemies/<cha_x>, generated/loadout/<weapon>), EffectReference slot ids (thin32, cracked), Gore groups.
Gen rules EFFID, MATTEX, GORE (docstrings below); folders found with them: fac_cyborgs/turrets, env_shared/water,
objectives/obj_common/{missile_silo,sam_site}, fac_bug/gore, fac_helldivers/gore; effect materials/textures in
content/effects/{materials,textures}/{weapon,glow,decals,chunks,explosion,fire,liquid,environment}/.
gpusolve searches (folder x 1-3 vocab words x solved tail) per faction, per owner group, per env package and base
shaders gave these rules:
  BASESHADER material parents of effect materials (8-byte refs in the material file; 161 unnamed parents with 2+
          children) = base shaders: every named base_shaders leaf x 1-2 modifiers (flipbook, distortion, space,
          doublesided, lit, premultiplied ...) in every base_shaders folder (unlit_additive_flipbook_distortion,
          mesh_particle_doublesided, decal_fire_flipbook). ~2.7M.
  RECPERM explosion / projectile / beam record and owner names -> <effect word>_<1-3 record tokens in any order> and
          the reverse, in the weapon / stratagem folders (explosion_110mm_rocket <- Rocket_110mm, explosion_mini_silo,
          tracer_illuminate_wm_turret, tracer_cyborg_siege_engine_mortar). ~26M.
  LODVAR  named effect leaf (minus _lod_near/_lod_far) x LOD / distance / _cold suffixes, and size-abbreviation and
          open/closed swaps (sparks_small_light_smoking_lod_near, destruction_gore_pile_med -> _lrg). ~30k.
  RAMPLUT content/effects/textures/ramps/ (colour LUT ramps of effect materials): <word>[_<word>]_lut_NN and
          <word>_lut_<word>_NN from effect texture/material leaf tokens (explosion_lut_02, energy_impact_lut_03,
          energy_lut_illuminate_01, fire_lut_03). ~0.5M.
  TEXNUM  named content/effects/** leaves (texture suffix stripped) x number 0..40 at each number token x texture
          suffixes (_nrm/_normal/_emissive/_data/_atlas/...): decal/scorch_01 -> scorch_01_nrm, scorch_02_emissive. ~0.9M.
          (gpusolve also found textures/decal/ and textures/dirt/: bug_acid[_nrm], adept_circle_01,
          web_splat_decal, snow_wind_01[_nrm], dirt/rocks_atlas_01[_nrm], dirt/debris_chunk_01.)
  DAMAGESEV fac_*/gore/<faction>_damage_<enemy>_<minor|severe|...> (cyborg_damage_hulk_severe; minor twins known). ~0.1M.
S4 rules (shapes from the vocabulary-free sibling solve; inputs: the named particles of every folder, also outside
content/effects):
  FAMSWAP one token swapped for a token learned to share its slot (+ all size words for a size word; the number of a
          trailing _NN 01..05): huge_panely_01 -> large_panely_02, medium_panely_01; fern_tree_01_short -> _tall. ~50k.
  ENDINGS leaf and its stem x the word endings learned for its folder category across roots (_short / _tall). ~0.1M.
  XOVER   folder leaf beginnings x other leaves' endings; rare-token pieces across matching folders of other roots
          (cyborg_turret_ + kill_shot_flash, thrust_ + illuminate_huge, outcast_glove_ + dodge). ~0.2M.
  big T / T2: particle heads x tokenedit words (index + google10k / words_alpha) x the long or one-off particle rests
          tokenedit's tail lists lack (cyborg_ + aa + _turret_rear_emissive, |thrust|_illuminate_wm_turret). 1.3e11 / 4.8e12.
"""
import os as _os, sys as _sys  # noqa: E401
_d = _os.path.dirname(_os.path.abspath(__file__))
while not _os.path.isfile(_os.path.join(_d, 'loop', 'paths.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'loop'))
import paths  # noqa: E402
import collections
import gzip
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import Emit, record_cache  # noqa: E402

ROOT = paths.ROOT
WORK = paths.WORK
CTX = os.path.join(WORK, 'context', 'particles')
BIG = os.path.join(WORK, 'patterns', 'particles', 'big')
UNNAMED = os.path.join(WORK, 'patterns', 'resources_unnamed.tsv')
NAMED = os.path.join(WORK, 'patterns', 'resources_named.tsv')
NAME_FILES = [paths.PUBLIC_NAMES,
              paths.CRACKED]
NAMEHASH = paths.NAMEHASH
TARGETS = paths.TARGETS
NL = '\n'

# effect roots: content/effects/fac_bug (singular, 111 names; the unit folders are content/fac_bugs, but
# content/effects/fac_bugs has no name). sib_dirs adds the env_shared_* / planet_* roots of the named effects.
# surface_effects is not a swap root: its folders hold <impact>_<surface> leaves only (gen_surface).
FAC = ['fac_helldivers', 'fac_bug', 'fac_cyborgs', 'fac_illuminate', 'fac_super_earth', 'env_shared', 'env_bugs',
       'env_cyborg', 'env_illuminate', 'env_super_earth', 'env_ship', 'objectives']
CAT = ['projectiles', 'support_weapons', 'primary_weapons', 'sidearm_weapons', 'throwables', 'casings', 'vehicle',
       'melee_weapons', 'backpacks', 'stratagems', 'vehicles', 'hellpod', 'weapon', 'equipment', 'structures',
       'weather', 'destruction', 'ambient', 'fire', 'smoke', 'sparks', 'props', 'explosions', 'impacts',
       'muzzle_flashes', 'trails', 'beams', 'gore', 'blood', 'status_effects', 'orbital', 'eagle', 'emplacements',
       'turrets', 'characters', 'enemies', 'buildings', 'fortifications', 'lights', 'samples', 'liquid', 'electric',
       'acid', 'gas', 'water', 'debris', 'dust', 'utilities', 'mission', 'objectives', 'units', 'shields',
       'abilities', 'attacks', 'deaths', 'spawners', 'spawner', 'cyborg_lights', 'mines', 'grenades', 'heavy_weapons',
       'attachments', 'attachment', 'exosuits', 'mechs', 'combat_walker', 'misc', 'shared', 'generic']
WORDS = ['explosion', 'trail', 'muzzle', 'muzzle_flash', 'impact', 'death', 'hit', 'destroyed', 'destruction', 'smoke',
         'fire', 'sparks', 'glow', 'light', 'idle', 'active', 'loop', 'charge', 'thruster', 'projectile', 'beam',
         'flash', 'fallback', 'large', 'small', 'medium', 'big', 'huge', 'dissipate', 'blood', 'gore', 'gib',
         'spawn', 'exhaust', 'engine', 'damaged', 'casing', 'steam', 'dust', 'debris', 'landing', 'shockwave',
         'tracer', 'electric', 'eye', 'shield', 'jet', 'backblast', 'warmup', 'cooldown', 'overheat', 'laser', 'dot',
         'open', 'close', 'land', 'drop', 'deploy', 'impact_ground', 'ambient', 'fog', 'leak', 'vent', 'spray', 'arc',
         'plasma', 'stun', 'gas', 'acid', 'incendiary', 'heavy', 'fx', 'effect', 'start', 'end', 'burst', 'ring',
         'circle', 'beacon', 'signal', 'light_red', 'light_green', 'blink', 'pulse', 'ignite', 'burn', 'burning']
TAILS = ['', '_01', '_02', '_fallback']


def snake(s):
    s = re.sub(r'([a-z0-9])([A-Z])', r'\1_\2', s)
    s = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1_\2', s)
    return re.sub(r'[^A-Za-z0-9]+', '_', s).strip('_').lower()


def known_names():
    out = {}
    for fn in NAME_FILES:
        if os.path.exists(fn):
            for line in open(fn, encoding='utf-8', errors='replace'):
                p = line.rstrip('\n').split('\t')
                if len(p) >= 3 and p[0] == 'murmur64':
                    out.setdefault(p[1], p[2])
    return out


# ---------------------------------------------------------------- extract
def extract():
    os.makedirs(CTX, exist_ok=True)
    d = json.load(gzip.open(record_cache(who='particles.py')))
    types = {}
    for fn in (UNNAMED, NAMED):
        for line in open(fn, encoding='utf-8'):
            t = line.rstrip('\n').split('\t')
            if t[0] in ('particles', 'prefab', 'entity'):
                types[t[1]] = t[0]
    n64 = known_names()
    inv = {v: k for k, v in n64.items()}
    hexes = {inv.get(k, k): v for k, v in types.items()}
    vocab = collections.Counter()
    ident = re.compile(r'^[A-Za-z][A-Za-z0-9_ .\-]{2,60}$')
    with open(os.path.join(CTX, 'owners.tsv'), 'w', encoding='utf-8') as o:
        for rk, rec in d.items():
            kind, _, rn = rk.partition(':')
            rn = rn.split('#')[0].split('+')[0]
            if rn.startswith('~'):
                rn = rn.split(':')[-1]
            if rn and not rn.startswith('0x'):
                vocab[rn.rsplit('/', 1)[1] if rn.startswith('content/') else snake(rn)] += 1
            for f, v in rec.items():
                for x in (v if isinstance(v, list) else [v]):
                    s = str(x)
                    if isinstance(x, str) and ident.match(s) and not s.startswith(('0x', 'nui_')):
                        vocab[snake(s)] += 1
                    s = s.lower()
                    if s.startswith('0x'):
                        s = s[2:].zfill(16)
                    elif s.startswith('content/'):
                        s = inv.get(s, s)
                    if s in hexes:
                        o.write('\t'.join([s, hexes[s], rk, re.sub(r'\[\d+\]', '[]', f)]) + NL)
    for w in ('', 'none', 'true', 'false'):
        vocab.pop(w, None)
    # weapon codenames: abilities / audio / loadout package / icon strings of entity records (lat_oneshot, grenadier)
    code = set()
    for rk, rec in d.items():
        if not rk.startswith('e:'):
            continue
        for f, x in rec.items():
            if not isinstance(x, str) or x.startswith('0x'):
                continue
            if any(s in f for s in ('audio_resource', 'ability', 'LoadoutPackage', 'marker_icon', 'projectile_type',
                                    'wwise', 'magazine_path', 'debug_name')) or 'content/audio' in x:
                for pre in ('complex_fire_', 'complex_reload_', 'assisted_reload_', 'avatar_', 'content/audio/wep_',
                            'content/audio/', 'packages/generated/loadout/', 'icon_strat_hud_',
                            'content/ui/shared/stratagem/'):
                    x = x.replace(pre, ' ')
                ts = [t for t in re.split(r'[^a-z0-9]+', x.lower()) if t]
                code |= runs(ts, 4)
    with open(os.path.join(CTX, 'codenames.txt'), 'w', encoding='utf-8') as o:
        o.write(NL.join(sorted(w for w in code if 2 < len(w) < 40 and re.match('^[a-z]', w))) + NL)
    scan_refs(hexes)
    datalib_ctx(n64, inv)
    with open(os.path.join(CTX, 'vocab.txt'), 'w', encoding='utf-8') as o:
        o.write(NL.join(w for w, _ in vocab.most_common() if re.match(r'^[a-z0-9_]{3,60}$', w)) + NL)
    print('wrote', CTX, file=sys.stderr)


def scan_refs(hexes):
    """Dump particles + prefabs (common.resdump, read-only) and 8-byte scan them for unit / particles / prefab
    hashes -> context/particles/refs.tsv (src, src type, dst, dst type)."""
    import struct
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import common
    rt = {}
    rfile = os.path.join(WORK, 'context', 'materials', 'resources.tsv')
    for line in open(rfile, encoding='utf-8'):
        t, h = line.rstrip('\n').split('\t')
        if t in ('unit', 'particles', 'prefab', 'speedtree'):
            rt[int(h, 16)] = t
    items = common.reslist(['particles', 'prefab'])
    tmp = os.path.join(CTX, 'dump')
    common.resdump(items, tmp)
    tname = {common.type_hash('particles'): 'particles', common.type_hash('prefab'): 'prefab'}
    with open(os.path.join(CTX, 'refs.tsv'), 'w', encoding='utf-8') as o:
        for fn in os.listdir(tmp):
            h, t = fn.split('.')
            b = open(os.path.join(tmp, fn), 'rb').read()
            seen = set()
            for i in range(len(b) - 7):
                v = struct.unpack_from('<Q', b, i)[0]
                if v in rt and v not in seen and v != int(h, 16):
                    seen.add(v)
                    o.write('%s\t%s\t%016x\t%s\n' % (h, tname.get(t, t), v, rt[v]))


DL_FILES = ['generated_surface_effect_settings', 'generated_destruction_settings', 'generated_hit_effect_settings',
            'generated_unit_effect_settings', 'generated_animation_event_trigger_settings', 'generated_weather_settings',
            'generated_distant_war_effect_settings', 'generated_planet_override_settings', 'generated_zone_data']
DATALIB_DIR = paths.DATALIB


def datalib_ctx(n64, inv):
    """Decode the data library files that the record cache lacks (games/hd2/datalib_decode.py) and write
    context/particles/dlctx.tsv (particle, file, json path, ancestor strings) and dlunits.tsv (particle, unit name)
    from DestructionHashMap (unit -> DestructionSettings index), UnitEffectSettings and AnimationEventTrigger
    unit_resource. 2,153 of the 2,700 unnamed effects are referenced in the raw data library files."""
    from common import datalib_decode
    dl = os.path.join(CTX, 'dl')
    os.makedirs(dl, exist_ok=True)
    datalib_decode(DATALIB_DIR, dl, DL_FILES, who='particles.py', quiet=True)   # exits non-zero if the decode fails
    ctx, units = dl_links(n64, inv)
    with open(os.path.join(CTX, 'dlctx.tsv'), 'w', encoding='utf-8') as o:
        for h, cs in ctx.items():
            for c in cs:
                o.write('\t'.join((h,) + c) + NL)
    with open(os.path.join(CTX, 'dlunits.tsv'), 'w', encoding='utf-8') as o:
        for h, us in units.items():
            for u in us:
                o.write('%s\t%s\n' % (h, u))


def dl_links(n64, inv, want_ctx=True):
    """Walk the decoded data library files in context/particles/dl/ -> (ctx: particle -> {(file, json path,
    ancestor strings)}, units: particle -> {unit names}). Unit names come from the known names passed in, so a call
    with the current index links particles to units named since the files were decoded (gen_dlunit calls it every
    round; dlunits.tsv from extract() holds the unit names known when extract ran: 265 unnamed particles with a unit
    there against 307 with the index at a later point)."""
    dl = os.path.join(CTX, 'dl')
    ps = set()
    for line in open(os.path.join(WORK, 'context', 'materials', 'resources.tsv'), encoding='utf-8'):
        t, h = line.rstrip('\n').split('\t')
        if t == 'particles':
            ps.add(h)

    def hx(v):
        if isinstance(v, str):
            return v[2:].zfill(16) if v.startswith('0x') else inv.get(v)
    ctx = collections.defaultdict(set)
    units = collections.defaultdict(set)

    def walk(o, anc, fn, path):
        if isinstance(o, dict):
            strs = []
            for k, v in o.items():
                if isinstance(v, str):
                    h = hx(v)
                    if h and h in ps:
                        continue
                    strs.append(n64.get(h, v) if h else v)
            anc2 = anc + [strs]
            for k, v in o.items():
                if isinstance(v, str):
                    h = hx(v)
                    if h and h in ps:
                        if want_ctx:
                            ctx[h].add((fn, path + '.' + k, ' | '.join(' '.join(s) for s in anc2 if s)))
                        for s in anc2:
                            for x in s:
                                if x.startswith('content/'):
                                    units[h].add(x)
                else:
                    walk(v, anc2, fn, path + '.' + k)
        elif isinstance(o, list):
            for x in o:
                walk(x, anc, fn, path)
    for fn in os.listdir(dl):
        data = json.load(open(os.path.join(dl, fn), encoding='utf-8'))
        walk(data, [], fn.replace('generated_', '').replace('.json', ''), '')
        if 'destruction' in fn:
            sets = [x for x in data if x['type'] == 'DestructionSettings']
            for x in data:
                if x['type'] != 'DestructionHashMap':
                    continue
                for e in x['value']['entries']:
                    k = hx(e['key']) if e['key'] else None
                    if not k or k not in n64 or e['index'] >= len(sets):
                        continue
                    for p in re.findall(r'"particle_effect": "([^"]+)"', json.dumps(sets[e['index']])):
                        h = hx(p)
                        if h:
                            units[h].add(n64[k])
    return ctx, units


def load_refs():
    fn = os.path.join(CTX, 'refs.tsv')
    if not os.path.exists(fn):
        return []
    return [line.rstrip('\n').split('\t') for line in open(fn, encoding='utf-8')]


def load_ctx():
    owners = []
    fn = os.path.join(CTX, 'owners.tsv')
    if not os.path.exists(fn):
        extract()
    for line in open(fn, encoding='utf-8'):
        owners.append(line.rstrip('\n').split('\t'))
    vocab = open(os.path.join(CTX, 'vocab.txt'), encoding='utf-8').read().split()
    return owners, vocab


def effect_names(n64):
    return sorted(n for n in n64.values() if n.startswith('content/effects/') and '/textures/' not in n
                  and '/materials/' not in n and '/base_shaders' not in n)


def runs(tokens, maxlen=4):
    out = set()
    for i in range(len(tokens)):
        for j in range(i + 1, min(len(tokens), i + maxlen) + 1):
            out.add('_'.join(tokens[i:j]))
    return out


def suffix_tokens(eff, n):
    tok = collections.Counter()
    for nm in eff:
        ts = nm.rsplit('/', 1)[1].split('_')
        for k in range(1, len(ts)):
            tok['_' + '_'.join(ts[k:])] += 3
        for t in ts:
            tok['_' + t] += 1
    for w in WORDS:
        tok['_' + w] += 2
    return [t for t, _ in tok.most_common(n) if len(t) > 1]   # keep 1-character tokens (_a, _b, _2)


# folders that hold one kind of leaf only: surface impacts (<impact>_<surface>, gen_surface) and camera shakes
NOSPRAY = ('/surface_effects', '/camera_shake')


def spray(dirs):
    """Folders for the generic leaf rules (OWNER, UNITREF, RECORD, HOT, SIB, EFFID, MUZZLE): not the surface_effects /
    camera_shake folders, where those leaves never fit (~48M of 310M per round, no hit)."""
    return [d for d in dirs if not any(x in d for x in NOSPRAY)]


def fixfac(d):
    """Mirrored effect folder of a content/fac_bugs/... unit: the effects root is fac_bug (singular)."""
    return d.replace('content/effects/fac_bugs', 'content/effects/fac_bug')


# ---------------------------------------------------------------- rules
def gen_owner(E, owners, n64):
    unnamed = {h for h, ty, rk, f in owners if h not in n64 and ty == 'particles'}
    ents = set()
    for h, ty, rk, f in owners:
        if h in unnamed and rk.startswith('e:content/'):
            ents.add(rk[2:])
    words = [''] + ['_' + w for w in WORDS]
    pre = [''] + [w + '_' for w in WORDS[:40]]
    for e in sorted(ents):
        p = e.split('/')
        dirs = set()
        rel = p[1:-1]
        for k in range(1, len(rel) + 1):
            dirs.add('content/effects/' + '/'.join(rel[:k]))
        if len(rel) >= 3:
            dirs.add('content/effects/%s/weapon/%s' % (rel[0], rel[2]))
            dirs.add('content/effects/%s/%s' % (rel[0], rel[-1]))
        if rel:
            dirs.add('content/effects/%s/weapon' % rel[0])
        stems = runs(p[-1].split('_')) | runs(p[-2].split('_'))
        for s in list(stems):
            for x in ('cha_', 'il_', 'cy_'):
                if s.startswith(x):
                    stems.add(s[len(x):])
        ds = sorted(set(spray(fixfac(dd) + '/' for dd in dirs)))
        E.product(ds, stems, words, TAILS)
        E.product(ds, pre[1:], stems)


def hot_dirs(eff):
    return sorted(set(n.rsplit('/', 1)[0] for n in eff))


def gen_record(E, owners, eff):
    leaves = set()
    for h, ty, rk, f in owners:
        if not rk.startswith('e:'):
            rn = rk.split(':', 1)[1].split('#')[0].split('+')[0]
            if rn.startswith('~'):
                rn = rn.split(':')[-1]
            if rn and not rn.startswith('0x'):
                s = snake(rn)
                ts = s.split('_')
                leaves |= {'_'.join(ts[k:]) for k in range(len(ts))}
                leaves.add(s)
    suf = [''] + ['_' + w for w in WORDS[:30]]
    E.product(spray(dd + '/' for dd in hot_dirs(eff)), leaves, suf, ('', '_fallback'))


def gen_hot(E, eff):
    leaves = set()
    for n in eff:
        ts = n.rsplit('/', 1)[1].split('_')
        for k in range(1, len(ts) + 1):
            leaves.add('_'.join(ts[:k]))
    suf = [''] + suffix_tokens(eff, 200)
    E.product(spray(dd + '/' for dd in hot_dirs(eff)), leaves, suf)


def fac_roots(eff):
    """FAC + the env_shared_<biome> / planet_<x> effect roots of named effects (env_shared_arctic, planet_desert_magma)."""
    extra = set()
    for n in eff:
        m = re.match(r'content/effects/(env_shared_[a-z]+|planet_[a-z_]+?)/', n)
        if m:
            extra.add(m.group(1))
    return FAC + sorted(extra - set(FAC))


def sib_dirs(eff):
    hot = hot_dirs(eff)
    sib = set(hot)
    fac = fac_roots(eff)
    for h in hot:
        p = h.split('/')
        for i in range(2, len(p)):
            alts = fac if p[i] in fac else (CAT if p[i] in CAT else [])
            for a in alts:
                q = list(p)
                q[i] = a
                sib.add('/'.join(q))
    for f in fac:
        for c in CAT:
            for mid in ('', 'weapon/', 'equipment/'):
                sib.add('content/effects/%s/%s%s' % (f, mid, c))
    return sorted(sib)


def gen_sib(E, eff):
    leaves = set(n.rsplit('/', 1)[1] for n in eff)
    E.product(spray(dd + '/' for dd in sib_dirs(eff)), leaves, ('', '_fallback'))


def gen_fallback(E, refs, n64):
    """A particle that references another particle: the child is almost always <parent>_fallback."""
    for s, st, d, dt in refs:
        if st != 'particles' or dt != 'particles':
            continue
        if s in n64 and d not in n64:
            E.line(n64[s] + '_fallback')
        elif d in n64 and s not in n64 and n64[d].endswith('_fallback'):
            E.line(n64[d][:-9])


def gen_unitref(E, refs, n64, eff):
    """Unnamed particle referencing a named unit (debris / spawned meshes): destruction effect of that unit."""
    hot = set(hot_dirs(eff))
    units = collections.defaultdict(set)
    for s, st, d, dt in refs:
        if st == 'particles' and s not in n64 and d in n64 and dt in ('unit', 'particles'):
            units[s].add(n64[d])
    pre = ['', 'destruction_', 'destroyed_', 'debris_', 'explosion_']
    suf = ['', '_destruction', '_destroyed', '_debris', '_explosion', '_gibs', '_dust', '_smoke', '_sparks', '_fire',
           '_hit', '_death', '_damaged', '_idle', '_active', '_trail', '_glow']
    for s, us in units.items():
        stems, dirs = set(), set(hot)
        for u in us:
            p = u.split('/')
            stems |= runs(p[-1].split('_'), 6)
            stems.add(p[-2])
            rel = p[1:-1]
            for k in range(1, len(rel) + 1):
                dirs.add('content/effects/' + '/'.join(rel[:k]))
            dirs.add('/'.join(p[:-1]))
            if p[-2] == 'units':
                dirs.add('/'.join(p[:-2]))
            for r in ('env_shared', 'env_cyborg', 'env_bugs', 'env_illuminate', 'env_super_earth'):
                dirs.add('content/effects/%s/destruction' % r)
        E.product(sorted(set(spray(fixfac(dd) + '/' for dd in dirs))), pre, stems, suf, TAILS)


def gen_dlunit(E, n64):
    """Unnamed effect -> unit from the raw data library (destruction map, unit effects, animation triggers):
    content/effects/<root>/destruction/[destruction_]<unit leaf runs>[_NN] and mirrored folders
    (destruction_bug_spawner_medium, destruction_ice_structure_01 in env_shared_arctic, planet_*/destruction)."""
    units = collections.defaultdict(set)
    if os.path.isdir(os.path.join(CTX, 'dl')):
        # rebuilt from dl/*.json with the current unit names (dlunits.tsv holds the names known when extract() ran)
        _, links = dl_links(n64, {v: k for k, v in n64.items()}, want_ctx=False)
        for h, us in links.items():
            if h not in n64:
                units[h] |= us
    else:
        fn = os.path.join(CTX, 'dlunits.tsv')
        if not os.path.exists(fn):
            return
        for line in open(fn, encoding='utf-8'):
            h, u = line.rstrip('\n').split('\t')
            if h not in n64:
                units[h].add(u)
    roots = ['env_shared', 'env_cyborg', 'env_bugs', 'env_illuminate', 'env_super_earth']
    pre = ['', 'destruction_', 'destroyed_']
    suf = ['', '_destruction', '_destroyed', '_debris', '_explosion', '_smoke', '_sparks', '_fire', '_glow',
           '_light', '_idle', '_active', '_death']
    tails = ['', '_01', '_02', '_03', '_fallback', '_01_fallback', '_large', '_small', '_medium']
    for h, us in units.items():
        dirs, stems = set(), set()
        for u in us:
            p = u.split('/')
            rel = p[1:-1]
            for r in roots + [p[1]]:
                dirs.add('content/effects/%s/destruction' % r)
                dirs.add('content/effects/%s/props' % r)
            for k in range(1, len(rel) + 1):
                dirs.add('content/effects/' + '/'.join(rel[:k]))
            for x in (p[-1], p[-2]):
                stems |= runs(x.split('_'), 6)
        E.product(sorted(set(fixfac(dd) + '/' for dd in dirs)), pre, stems, suf, tails)


def gen_destruct(E, n64, eff):
    """env_*/destruction/[destruction_]<any known unit leaf>[_fallback]."""
    dirs = set(d for d in hot_dirs(eff) if d.endswith('/destruction'))
    for r in ('env_shared', 'env_cyborg', 'env_bugs', 'env_illuminate', 'env_super_earth', 'env_ship'):
        dirs.add('content/effects/%s/destruction' % r)
    leaves = set()
    for n in n64.values():
        if (n.startswith('content/') and not n.startswith('content/audio/') and '/textures/' not in n
                and '/materials/' not in n and '/animation' not in n):
            lf = n.rsplit('/', 1)[1]
            # not the numeric content/audio/<id> leaves (140k of 159k leaves, no hit) or any other all-digit leaf
            if re.match(r'^[a-z0-9_]{3,50}$', lf) and not lf.isdigit():
                leaves.add(lf)
    E.product([dd + '/' for dd in sorted(dirs)], ('', 'destruction_'), leaves,
              ('', '_fallback', '_01', '_destruction', '_destroyed'))


MUZZLE_SUF = ['', '_muzzleflash', '_muzzleflash_fallback', '_muzzleflash_01', '_muzzleflash_large', '_muzzleflash_small',
              '_charge_up', '_charge', '_muzzle', '_muzzle_flash', '_fallback', '_overheat', '_steam', '_smoke',
              '_charge_muzzleflash', '_charge_up_loop', '_loop']


def gen_muzzle(E, n64, eff):
    """Weapon folders x ('' | muzzleflash_) x weapon / vehicle / turret leaves and their token runs x muzzle suffixes
    (laser_rifle_muzzleflash, muzzleflash_heavy_mg, railgun_charge_up, plasma_pistol_muzzleflash_small)."""
    dirs = set(d for d in hot_dirs(eff) if '/weapon' in d)
    for f in ('fac_helldivers', 'fac_cyborgs', 'fac_illuminate', 'fac_bug'):
        for c in ('', '/primary_weapons', '/support_weapons', '/sidearm_weapons', '/stratagems', '/vehicles'):
            dirs.add('content/effects/%s/weapon%s' % (f, c))
    leaves = set()
    for n in n64.values():
        if n.startswith('content/fac_') and '/textures/' not in n and '/materials/' not in n and '/animation' not in n:
            p = n.split('/')
            for x in p[-2:]:
                ts = x.split('_')
                if len(ts) <= 6:
                    leaves |= runs(ts, 4)
    cfn = os.path.join(CTX, 'codenames.txt')
    if os.path.exists(cfn):
        leaves |= set(open(cfn, encoding='utf-8').read().split())
    leaves = {lf for lf in leaves if re.match(r'^[a-z][a-z0-9_]{2,40}$', lf)}
    dirs = sorted(spray(dirs))
    E.product([dd + '/' for dd in dirs], leaves, MUZZLE_SUF)
    E.product([dd + '/muzzleflash_' for dd in dirs], leaves)


MUZZLE_CLASS = ('standard shotgun laser plasma heavy light medium small large pistol smg rifle sniper mg lmg hmg cyborg '
                'revolver marksman antitank mortar minigun cannon rocket missile grenade flame arc beam').split()
MUZZLE_TAIL = ['', '_01', '_02', '_03', '_04', '_05', '_fallback', '_01_fallback']


def gen_muzzle_att(E, n64):
    """MUZZLEATT: shared muzzle flashes are named by class + muzzle attachment / codename /
    weapon words, often numbered: muzzleflash_standard_naked_01 (26 users), muzzleflash_standard_compensator_01,
    _flashhider_01, _muzzlebreak_01, muzzleflash_standard_naked_nacho, muzzleflash_shotgun_standard_nacho,
    muzzleflash_laser_long_01, muzzleflash_laser_hotshot_01..04, muzzleflash_mortar_turret_01, muzzleflash_cyborg_rpg,
    muzzleflash_cyborg_missile_pod. Words: class words + tokens of equipment/attachment/muzzle unit names + equipment
    folder tokens; folders: the weapon effect folders."""
    words = set(MUZZLE_CLASS)
    for n in n64.values():
        if n.startswith('content/fac_helldivers/equipment/') or n.startswith('content/fac_cyborgs/equipment/'):
            p = n.split('/')
            for x in p[4:6]:
                if x.startswith('muzzle_'):
                    x = x[7:]
                words |= set(x.split('_'))
                words.add(x)
    words = sorted(w for w in words if re.match(r'^[a-z0-9][a-z0-9_]{0,40}$', w))
    small = MUZZLE_CLASS + ['naked', 'compensator', 'flashhider', 'muzzlebreak', 'suppressor', 'duckbill', 'choke',
                            'full_choke', 'half_choke', 'nacho', 'risk', 'helghast', 'long', 'short', 'turret',
                            'hotshot', 'pod', 'triple_barrel', 'double_barrel']
    dirs = ['content/effects/fac_helldivers/weapon/%s' % c for c in
            ('primary_weapons', 'support_weapons', 'sidearm_weapons', 'stratagems')] + [
        'content/effects/fac_helldivers/stratagems', 'content/effects/fac_cyborgs/weapon',
        'content/effects/fac_illuminate/weapon']
    E.product([d + '/muzzleflash_' for d in dirs], small, ['_' + b for b in words] + [''], MUZZLE_TAIL)


TRACER_SIZES = ('tiny', 'small', 'medium', 'large', 'huge')
TRACER_TAILS = ('_muzzle_heat', '_heat', '_ap_explosion', '_explosion', '_trail', '_muzzle', '_muzzleflash')


def gen_tracer(E, owners, n64):
    """TRACER: tracer_<size>_<owner tokens> / <owner tokens>_<tail> in the helldiver weapon effect folders."""
    import itertools
    toks = set()
    for h, ty, rk, f in owners:
        if ty != 'particles' or h in n64:
            continue
        r = re.sub(r'^[a-z]+:', '', rk)
        r = re.sub(r'~[a-z_]+:', '', r)
        if r.startswith('0x') or r.startswith('#'):
            continue
        t = [x for x in re.split(r'[_#/]+', r.rsplit('/', 1)[-1].lower()) if x and x != 'content']
        for k in (1, 2, 3):
            for c in itertools.combinations(t[:6], k):
                toks.add('_'.join(c))
    B = 'content/effects/fac_helldivers/weapon/'
    ds = [B + d + '/' for d in ('projectiles', 'primary_weapons', 'sidearm_weapons', 'support_weapons', 'throwables')]
    toks = sorted(toks)
    E.product([d + 'tracer_' for d in ds], TRACER_SIZES, ['_' + x for x in toks])
    E.product([d + 'tracer_' for d in ds], toks, [''] + ['_' + s for s in TRACER_SIZES])
    E.product(ds, toks, TRACER_TAILS)


def gen(E=None):
    """Every rule's candidates through E (Emit(): text lines on stdout; Emit(path): products for namehash batch)."""
    own = E is None
    if own:
        E = Emit()
    n64 = known_names()
    owners, vocab = load_ctx()
    gen_muzzle_att(E, n64)
    refs = load_refs()
    eff = effect_names(n64)
    gen_fallback(E, refs, n64)
    gen_unitref(E, refs, n64, eff)
    gen_destruct(E, n64, eff)
    gen_dlunit(E, n64)
    gen_muzzle(E, n64, eff)
    gen_owner(E, owners, n64)
    gen_tracer(E, owners, n64)
    gen_record(E, owners, eff)
    gen_hot(E, eff)
    gen_sib(E, eff)
    gen_effid(E, n64, eff)
    gen_mattex(E, n64)
    gen_gore(E)
    gen_weather(E, n64)
    gen_numsib(E, eff)
    gen_baseshader(E, n64)
    gen_damagesev(E, n64)
    gen_recperm(E)
    gen_lodvar(E, n64)
    gen_ramplut(E, n64)
    gen_texnum(E, n64)
    gen_surface(E, n64)
    gen_famswap(E, n64, eff)
    gen_endings(E, n64, eff)
    gen_xover(E, n64, eff)
    if own:
        E.close()


def gen_batch(path):
    """The same candidates as `gen`, written as products (folders x stems x suffixes) for `namehash batch`."""
    E = Emit(path)
    gen(E)
    E.close()


WEATHER_WORDS = ('rain snow ash ember embers sand dust storm sandstorm snowstorm blizzard fog mist spore spores leaves '
                 'falling smoke acid toxic ion lightning hail sleet heat haze gloom pollen bugs flies fireflies wind '
                 'blood red blue green purple fire meteor static').split()
WEATHER_INT = ['', 'light', 'medium', 'heavy', 'small', 'large', 'thin', 'thick', 'distant', 'local']
WEATHER_VAR = ['', '_acid', '_toxic', '_red', '_blue', '_night', '_dark', '_gloom', '_spore', '_fallback', '_camera']


def gen_weather(E, n64):
    """WEATHER: weather camera effects (weather_settings camera_effects / distant
    weather effects) are content/effects/<root>/weather/weather_<w>[_<intensity>][_NN][_<variant>] and
    content/effects/env_shared/ambient/ambient_<w>[_<w2>][_<w3>]_NN: weather_rain_light_01/02, weather_snow_heavy_01,
    weather_ash_light, weather_rain_heavy_01_acid, planet_forest_swamp/weather/weather_rain_light_toxic,
    ambient_falling_leaves_01, ambient_embers_ash_smoke_01 (14 names). Roots: env_shared + every env_shared_* /
    planet_* root of a known name. ~0.7M."""
    roots = {'env_shared'}
    for v in n64.values():
        m = re.match(r'content/(env_shared_[a-z]+|planet_[a-z_]+?)/', v)
        if m:
            roots.add(m.group(1))
    # vocabulary: the fixed list + the tokens of every named ambient / weather effect leaf (ambient_paper_air_falling
    # is ambient_embers_air_falling with one word swapped; `air` and `falling` were in no list)
    words = set(WEATHER_WORDS)
    for v in n64.values():
        if re.match(r'content/effects/[a-z_]+/(ambient|weather)/', v):
            words |= {t for t in v.rsplit('/', 1)[1].split('_') if t and not t.isdigit()}
    words = sorted(words - {'ambient', 'weather'})
    nums = ['', '_01', '_02', '_03', '_04']
    E.product(['content/effects/%s/weather/weather_' % r for r in sorted(roots)], words,
              [('_' + i if i else '') for i in WEATHER_INT], nums, WEATHER_VAR)
    stems = []
    for a in words:
        for b in [''] + words:
            for c in [''] + words:
                if c and not b:
                    continue
                stems.append('_'.join(x for x in (a, b, c) if x))
    E.product(['content/effects/env_shared/ambient/ambient_'], stems, nums)


def gen_gore(E):
    """GORE: Gore.gore_groups[].{gib,dismemberment}_effects[].{body,limb}.particles are
    content/effects/fac_<f>/gore/dismemberment_<race>_<part>_<size>_01[_fallback]: race bug / cyborg / human
    (fac_helldivers) / hulk; part body / limb / gib / head / chest / arm; size small / medium / large (21 found,
    e.g. dismemberment_bug_gib_large_01, dismemberment_cyborg_limb_medium_01_fallback, dismemberment_hulk_arm_01,
    dismemberment_cyborg_chest). Also <enemy>_head_explode, meatglue_weakspot_gib_01, <x>_blood_decal(s)."""
    races = ('bug cyborg cyborgs human helldiver illuminate voteless squid seaf hulk berserker devastator charger '
             'warrior hunter scavenger boomer bile titan impaler stalker strider overseer elite harvester watcher '
             'fleshmob meatglue tripod conscript soldier lieutenant').split()
    parts = ('body limb gib head chest arm leg torso neck backpack pelvis spine weakspot tail eye sack shell plate '
             'jaw').split()
    for fac in ('fac_bug', 'fac_cyborgs', 'fac_illuminate', 'fac_helldivers', 'fac_super_earth'):
        for pre in ('dismemberment', 'gib', 'gore', 'death'):
            E.product(['content/effects/%s/gore/%s_' % (fac, pre)], races, ['_' + p for p in parts],
                      ('', '_small', '_medium', '_large', '_huge'), ('', '_01', '_02', '_03'), ('', '_fallback'))
        E.product(['content/effects/%s/gore/' % fac], races, ('_head_explode', '_blood_decal', '_blood_decals'))


def _thin_names():
    out = {}
    for fn in NAME_FILES:
        if os.path.exists(fn):
            for line in open(fn, encoding='utf-8', errors='replace'):
                p = line.rstrip('\n').split('\t')
                if len(p) >= 3 and p[0] == 'thin32':
                    out.setdefault(p[1], p[2])
    return out


def gen_effid(E, n64, eff):
    """EFFID: the thin32 slot names next to an effect -- EffectReference effects[].id and
    .node_id in the entity records, unit_effect_settings node_id, animation_event_trigger animation_event / node_id
    (cracked with word lists; ~450 merged as thin32) -- are often the effect's leaf or part of it
    (cyborg_elite_projectile_muzzle, geyser_idle -> env_shared/water/geyser_idle_01, fx_frenzy ->
    fac_bug/warrior_frenzy_01, large_missile_thruster -> objectives/obj_common/missile_silo/). Folders: named effect
    folders + the owner's mirrored folder and parents + fac/<owner stem>/; leaves: slot name (minus fx_/l_/r_) x
    owner leaf runs, both orders, x tails."""
    n32 = _thin_names()
    unn = set()
    for line in open(UNNAMED, encoding='utf-8'):
        t = line.split('\t')
        if t[0] == 'particles' and t[1] not in n64:
            unn.add(t[1])
    per = collections.defaultdict(lambda: [set(), set()])

    def core(s):
        s = s.lower().lstrip('~')
        r = {s}
        for pre in ('fx_', 'vfx_', 'l_', 'r_', 'left_', 'right_'):
            if s.startswith(pre):
                r.add(s[len(pre):])
        for suf in ('_fx', '_vfx', '_effect', '_01'):
            if s.endswith(suf):
                r.add(s[:-len(suf)])
        return r

    def name32(v):
        v = str(v)
        if v.startswith('~'):
            return v[1:]
        try:
            return n32.get('%08x' % int(v))
        except ValueError:
            return None
    d = json.load(gzip.open(record_cache(who='particles.py')))
    for k, v in d.items():
        if not k.startswith('e:'):
            continue
        e = collections.defaultdict(dict)
        for f2, x in v.items():
            m = re.match(r'EffectReference\.effects\[(\d+)\]\.(effect\.particle_effect|id|effect\.node_id)$', f2)
            if m:
                e[m.group(1)][m.group(2).split('.')[-1]] = x
        if not e:
            continue
        op = k[2:].split('#')[0].split('+')[0] if k.startswith('e:content/') else v.get('Unit.unit_path')
        for r in e.values():
            p = str(r.get('particle_effect', '')).lower()
            p = p[2:].zfill(16) if p.startswith('0x') else p
            if p not in unn:
                continue
            for s in (name32(r.get('id', '')), name32(r.get('node_id', ''))):
                if s:
                    per[p][0] |= core(s)
            if isinstance(op, str) and '/' in op:
                per[p][1].add(op)
    dl = os.path.join(CTX, 'dl')
    for fn, key in (('generated_unit_effect_settings.json', 'effects'),
                    ('generated_animation_event_trigger_settings.json', 'event_triggers')):
        if not os.path.exists(os.path.join(dl, fn)):
            continue
        for s in json.load(open(os.path.join(dl, fn))):
            for st in s['value']['settings']:
                u = str(st['unit_resource'])
                u = n64.get(u[2:].zfill(16), u) if u.startswith('0x') else u
                for t in st[key]:
                    ef = t['effect'] if 'effect' in t else t
                    p = str(ef['particle_effect']).lower()
                    p = p[2:].zfill(16) if p.startswith('0x') else p
                    if p not in unn:
                        continue
                    for vv in (t.get('animation_event'), ef.get('node_id')):
                        if isinstance(vv, int) and vv and n32.get('%08x' % vv):
                            per[p][0] |= core(n32['%08x' % vv])
                    if u.startswith('content/'):
                        per[p][1].add(u)
    base = set(x.rsplit('/', 1)[0] for x in eff if '/' in x)
    for p, (cores, ops) in per.items():
        if not cores:
            continue
        stems, folders = {''}, set(base)
        for op in ops:
            dd, leaf = op.rsplit('/', 1)
            ts = [t for t in leaf.split('_') if t]
            if ts and ts[0] in ('cha', 'il', 'cy', 'se'):
                ts = ts[1:]
            stems |= runs(ts)
            x = fixfac('content/effects/' + (dd[8:] if dd.startswith('content/') else dd))
            while x.count('/') >= 2:
                folders.add(x)
                x = x.rsplit('/', 1)[0]
        fs = sorted(spray(fo + '/' for fo in folders))
        tails = ('', '_01', '_02', '_fallback')
        st = sorted(s for s in stems if s)
        E.product(fs, cores, tails)                                   # stem '': the slot name alone
        E.product(fs, st, ['_' + c for c in sorted(cores)], tails)            # <stem>_<slot>
        E.product(fs, cores, ['_' + s for s in st], tails)            # <slot>_<stem>


def gen_mattex(E, n64):
    """MATTEX: effect materials and textures mirror each other's leaf:
    content/effects/materials/<sub>/[m_]<leaf> <-> content/effects/textures/<sub>/<leaf>[_nac/_nar/_data/_emissive/
    _nrm/_atlas...] (web_artillery_projectile, fly_01, seed_01, tracer_01/03, plasma_explosion). Bases are every
    effects material / texture / effect leaf, stripped of texture suffixes and _NN, in every effects material /
    texture subfolder (~3.4M). A wider token search (subfolder x T x _T x _T) found
    glow_large_flash_02, muzzleflash_side_small_01, explosion_ring_01, liquid_splat_03_data, base_shaders/
    muzzleflash_base, uber_shield_base."""
    subs = set('liquid smoke weapon fire sparks decals debris dust electric explosion energy glow light noise '
               'shockwave beam trails chunks clouds gore blood water snow screen_effects lens_flares environment'
               .split())
    suf = ['', '_nac', '_nar', '_data', '_nrm', '_normal', '_albedo', '_emissive', '_mask', '_alpha', '_n',
           '_diffuse', '_color', '_flipbook', '_atlas', '_sss', '_00', '_01', '_02', '_03', '_npd', '_dist']
    leaves = set()
    for n in n64.values():
        if not n.startswith('content/effects/'):
            continue
        m = re.match(r'content/effects/(materials|textures)/(.+)/[^/]+$', n)
        if m:
            subs.add(m.group(2))
        leaves.add(n.rsplit('/', 1)[1])
    bases = set()
    for b in leaves:
        bases.add(b)
        bases.add(re.sub(r'_\d+$', '', b))
        if b.startswith('m_'):
            bases.add(b[2:])
        for s in suf:
            if s and b.endswith(s):
                bases.add(b[:-len(s)])
    subs = sorted(subs)
    E.product(['content/effects/textures/%s/' % sub for sub in subs], bases, suf)
    E.product(['content/effects/materials/%s/%s' % (sub, m) for sub in subs for m in ('', 'm_')], bases,
              ('', '_01', '_02', '_emissive'))


SURF_B = 'content/effects/surface_effects/'
SURF_FILE = os.path.join(CTX, 'dl', 'generated_surface_effect_settings.json')
# variants after the surface token (named: _stun 16, _heavy 9, _rift (wood_rift 9, flesh_rift), _bug (flesh_bug));
# _fallback is a separate tail
SURF_VAR = ['', '_stun', '_heavy', '_light', '_rift', '_bug', '_cheap', '_small', '_medium', '_large', '_huge',
            '_deep', '_shallow', '_01', '_02']
SURF_TAIL = ('', '_fallback')
SURF_SIZE = 'tiny small light medium heavy large huge big cheap'.split()
SURF_VEHICLE = ('vehicle vehicles tank shuttle dropship pelican frv apc mech exosuit walker wheel wheels track tracks '
                'tread treads hover engine drive roll siege war machine car truck bike boat').split()


def _impact_word(i):
    """Surface impact type name as written in the settings: projectile_solid_large, ~surface_impact_type:tank+1 -> tank,
    ~surface_impact_type_of:illuminate_TripodEyeCannon -> illuminate_tripod_eye_cannon; #NNN (unnamed) -> None."""
    if i.startswith('#'):
        return None
    if i.startswith('~'):
        i = i.split(':', 1)[1]
    i = re.sub(r'[+#]\d+.*$', '', i)
    return snake(i) or None


def surface_vocab(n64):
    """SURFACE context: (named folders, impact names, surface tokens, variants, extra heads).
    Surface tokens: every material type of the surface effect settings (snow_deep) as written, fused (snowdeep) and
    split (snow, deep), and the surface part of every named surface_effects leaf; heads: leaf beginnings of named
    leaves that are not their folder's name (shrapnel/chainsaw_concrete, impact_small/impact_medium_sand)."""
    imps, mats = set(), set()
    if os.path.exists(SURF_FILE):
        for e in json.load(open(SURF_FILE, encoding='utf-8'))[0]['value']['~surface_effect_infos']:
            w = _impact_word(e['~surface_impact_type'])
            if w:
                imps.add(w)
            if not e['~surface_material_type'].startswith('#'):
                mats.add(e['~surface_material_type'])
    surf = {'default', 'leaves', 'foliage', 'flesh', 'bone'}
    for m in mats:
        surf |= {m, m.replace('_', '')} | set(m.split('_'))
    folders = collections.defaultdict(set)
    for n in n64.values():
        if n.startswith(SURF_B) and n.count('/') == 4:
            f, lf = n[len(SURF_B):].split('/')
            folders[f].add(lf)
    var, heads = set(SURF_VAR), set()
    allheads = sorted(set(folders) | imps, key=len, reverse=True)
    for f, lfs in folders.items():
        for lf in lfs:
            if lf.endswith('_fallback'):
                lf = lf[:-9]
            if lf == f:     # F_fallback
                continue
            h = f if lf.startswith(f + '_') else next((x for x in allheads if lf.startswith(x + '_')), None)
            if h is None:   # chainsaw_concrete: head = all but the last token
                h = lf.rsplit('_', 1)[0]
            heads.add(h)
            rest = lf[len(h) + 1:]
            if not rest:
                continue
            s = next((x for x in sorted(surf, key=len, reverse=True) if rest == x or rest.startswith(x + '_')), None)
            if s is None:
                surf.add(rest.split('_')[0])
                s = rest.split('_')[0]
            if rest != s:
                var.add(rest[len(s):])
    return sorted(folders), sorted(imps), sorted(surf), sorted(var), sorted(heads - set(folders))


def gen_surface(E, n64):
    """SURFACE: content/effects/surface_effects/<F>/<H>_<surface>[_<variant>][_fallback],
    usually H = F (projectile_medium/projectile_medium_snowdeep_stun, footstep_human_jog/footstep_human_jog_wood_rift);
    11 *_snowdeep names were found this way. F: named folders + every surface impact type name of
    generated_surface_effect_settings (259 types; e.g. explosion_huge_cheap, vehicle_shuttle_hover). H in a named
    folder: the folder, every other folder / impact name and the odd heads of named leaves (shrapnel/chainsaw_metal,
    impact_small/impact_medium_sand, plasma_medium/plasma_large_default). ~20M. The folders of the remaining ~94
    unnamed surface particles are searched by `big` (job S)."""
    folders, imps, surf, var, heads = surface_vocab(n64)
    su = ['_' + s for s in surf]
    fs = sorted(set(folders) | set(imps))
    E.product([SURF_B + f + '/' + f for f in fs], su, var, SURF_TAIL)            # F/F_<surface>...
    E.product([SURF_B + f + '/' + f for f in fs], [v for v in var if v] + ['_fallback'])   # F/F_fallback, F/F_bug
    other = sorted(set(fs) | set(heads))
    E.product([SURF_B + f + '/' for f in folders], other, su, var, SURF_TAIL)    # named F/<other head>_<surface>


def surface_big_heads(n64):
    """Folder names for the SURFACE folder search: F = 1-3 tokens of the impact type and named folder names plus size
    and vehicle words: every token run (1-3) of those names, every ordered pair of tokens, a 2-token run with one more
    token before / inside / after it, and every 3-token sequence of size / vehicle / folder-name tokens.
    (explosion_huge_cheap, vehicle_medium_wheel, footstep_bot_fabricator, cyborg_siege_engine, body_large_slide)."""
    folders, imps, surf, var, heads = surface_vocab(n64)
    names = sorted(set(folders) | set(imps))
    V = set(SURF_SIZE) | set(SURF_VEHICLE)
    R = set()
    for x in names:
        ts = x.split('_')
        V |= set(ts)
        R |= runs(ts, 3)
    V = sorted(t for t in V if t and not re.fullmatch(r'\d+(st|nd|rd|th)', t))
    F = set(R) | set(V)
    for a in V:
        for b in V:
            if a != b:
                F.add(a + '_' + b)
    r2 = [r.split('_') for r in R if r.count('_') == 1]
    for a, b in r2:
        for t in V:
            if t not in (a, b):
                F.update(('%s_%s_%s' % (t, a, b), '%s_%s_%s' % (a, t, b), '%s_%s_%s' % (a, b, t)))
    S3 = sorted(set(SURF_SIZE) | set(SURF_VEHICLE) | {t for f in folders for t in f.split('_')})
    for a in S3:
        for b in S3:
            if b == a:
                continue
            for c in S3:
                if c != a and c != b:
                    F.add('%s_%s_%s' % (a, b, c))
    return sorted(F), surf, var


# ---------------------------------------------------------------- big
def big():
    os.makedirs(BIG, exist_ok=True)
    n64 = known_names()
    owners, vocab = load_ctx()
    eff = effect_names(n64)
    allnames = list(n64.values())
    leaves = set(w for w in vocab if len(w) <= 60)
    for n in eff:
        ts = n.rsplit('/', 1)[1].split('_')
        for k in range(1, len(ts) + 1):
            leaves.add('_'.join(ts[:k]))
    tok = collections.Counter()
    for n in eff:
        for t in n.rsplit('/', 1)[1].split('_'):
            tok[t] += 20
    for n in allnames:
        if n.startswith('content/effects/'):
            for t in n.rsplit('/', 1)[1].split('_'):
                tok[t] += 5
    for w in sorted(leaves):   # a set: sorted, so the most_common cut-off below does not depend on the hash seed
        for t in w.split('_'):
            tok[t] += 1
    for n in allnames:
        if n.startswith('content/'):
            for t in re.split(r'[/_]', n):
                tok[t] += 0.2
    top = [t for t, _ in tok.most_common(4000) if t and len(t) <= 20]

    def w(name, lines):
        with open(os.path.join(BIG, name), 'w', encoding='utf-8') as o:
            o.write(NL.join(lines) + NL)
    w('dirs_sib.txt', spray(d + '/' for d in sib_dirs(eff)))   # not surface_effects / camera_shake (job S covers them)
    w('dirs_hot.txt', spray(d + '/' for d in hot_dirs(eff)))
    w('leaves.txt', sorted(leaves))
    w('suffixes.txt', ['<empty>'] + suffix_tokens(eff, 600))
    w('t1.txt', top)
    w('t2.txt', ['_' + t for t in top])
    w('t1s.txt', top[:1000])
    w('t2s.txt', ['_' + t for t in top[:1000]])
    w('tails.txt', ['<empty>', '_01', '_02', '_fallback', '_explosion', '_trail', '_large', '_small', '_medium'])
    # D: gore folders x 3 gore/enemy words x tails (dismemberment_illuminate_limb_01, illuminate_death_small)
    gore = set('death gib gibs dismember dismemberment limb limbs body torso head arm leg blood bleed splat splatter '
               'spray burst chunks debris sparks smoke oil fluid cyborg cyborgs bot automaton bug bugs terminid '
               'illuminate human helldiver seaf small medium large huge heavy light big explosion overkill gore '
               'acid fire electric gas squid corpse splash goo ichor guts meat flesh metal organic generic mist '
               'cloud trail drip'.split())
    for n in allnames:
        m = re.match(r'content/fac_\w+/cha_([a-z0-9_]+)/', n)
        if m:
            gore.add(m.group(1))
            gore |= set(m.group(1).split('_'))
    gore = sorted(gore)
    w('gore_dirs.txt', ['content/effects/%s/%s/' % (f, s) for f in FAC[:5] + ['env_shared']   # fac_bug (singular)
                        for s in ('gore', 'blood', 'deaths', 'gibs')])
    w('gore_w1.txt', gore)
    w('gore_w2.txt', ['<empty>'] + ['_' + x for x in gore])
    w('gore_tails.txt', ['<empty>', '_01', '_02', '_fallback', '_large', '_small', '_medium'])
    # E: bug faction (content/effects/fac_bug/, singular) x 3 words from bug enemy names + named fac_bug leaves
    bug = set('explosion exploding puke spit spitter death spawn artillery muzzleflash muzzle bile acid gas burrow '
              'unburrow emerge trail projectile impact hit splash spray cloud blood gore small medium large huge '
              'fallback idle glow loop charge attack scream fly land dust debris drool vomit breath body head'.split())
    bdirs = {'content/effects/fac_bug/'}
    for n in allnames:
        m = re.match(r'content/fac_bugs/cha_([a-z0-9_]+)/', n)
        if m:
            bug |= runs(m.group(1).split('_'), 3)
            bdirs.add('content/effects/fac_bug/%s/' % m.group(1))
        if n.startswith('content/effects/fac_bug/'):
            bug |= set(re.split('[/_]', n[len('content/effects/fac_bug/'):]))
            if n.count('/') > 3:
                bdirs.add(n.rsplit('/', 1)[0] + '/')
    bug = sorted(x for x in bug if x)
    w('bug_dirs.txt', sorted(bdirs))
    w('bug_w1.txt', bug)
    w('bug_w2.txt', ['<empty>'] + ['_' + x for x in bug])
    w('bug_tails.txt', ['<empty>', '_01', '_fallback'])
    # S: SURFACE folder search for the ~94 unnamed surface particles in folders with no named file (explosion_huge_cheap,
    # vehicle_shuttle_hover, body_large_slide, tank / cyborg_siege_engine, footstep_bot_fabricator_*):
    # surface_effects/F/F_ x surface x variant x tail, F = 1-3 tokens (surface_big_heads). ~2.6e8.
    sheads, ssurf, _ = surface_big_heads(n64)
    w('surf_heads.txt', [SURF_B + f + '/' + f + '_' for f in sheads])
    w('surf_surf.txt', [s for s in ssurf if s not in ('deep', 'shallow', 'thick', 'thin', 'short', 'tall', 'bug')])
    w('surf_var.txt', ['<empty>', '_stun', '_heavy', '_light', '_rift', '_cheap'])
    w('surf_tails.txt', ['<empty>', '_fallback'])
    # T (S4): particle token edit, the long / one-off rests that tokenedit's tail list leaves out (lte_parts)
    th, tw, tt, tw2, tt2 = lte_parts(n64, eff)
    w('lte_heads.txt', th)
    w('lte_words.txt', tw)
    w('lte_tails.txt', tt)
    w('lte_words_dict.txt', tw2)
    w('lte_tails_dict.txt', tt2)
    b = BIG
    print('# T: %d heads x %d words x %d tails = %.2e' % (len(th), len(tw), len(tt), len(th) * len(tw) * len(tt)))
    print('%s product %s %s/T.tsv 8 %s/lte_heads.txt %s/lte_words.txt %s/lte_tails.txt' % (NAMEHASH, TARGETS, b, b, b, b))
    if tw2:
        print('# T2: %d heads x %d words x %d tails = %.2e' % (len(th), len(tw2), len(tt2),
                                                              len(th) * len(tw2) * len(tt2)))
        print('%s product %s %s/T2.tsv 8 %s/lte_heads.txt %s/lte_words_dict.txt %s/lte_tails_dict.txt'
              % (NAMEHASH, TARGETS, b, b, b, b))
    print('%s product %s %s/S.tsv 8 %s/surf_heads.txt %s/surf_surf.txt %s/surf_var.txt %s/surf_tails.txt'
          % (NAMEHASH, TARGETS, b, b, b, b, b))
    print('%s product %s %s/E.tsv 8 %s/bug_dirs.txt %s/bug_w1.txt %s/bug_w2.txt %s/bug_w2.txt %s/bug_tails.txt'
          % (NAMEHASH, TARGETS, b, b, b, b, b, b))
    print('%s product %s %s/D.tsv 8 %s/gore_dirs.txt %s/gore_w1.txt %s/gore_w2.txt %s/gore_w2.txt %s/gore_tails.txt'
          % (NAMEHASH, TARGETS, b, b, b, b, b, b))
    print('%s product %s %s/A.tsv 8 %s/dirs_sib.txt %s/leaves.txt %s/suffixes.txt' % (NAMEHASH, TARGETS, b, b, b, b))
    print('%s product %s %s/B.tsv 8 %s/dirs_hot.txt %s/t1.txt %s/t2.txt %s/tails.txt' % (NAMEHASH, TARGETS, b, b, b,
                                                                                            b, b))
    print('%s product %s %s/C.tsv 8 %s/dirs_sib.txt %s/t1s.txt %s/t2s.txt' % (NAMEHASH, TARGETS, b, b, b, b))



def gen_numsib(E, eff):
    """NUMSIB: number sweep of named effect leaves (flamethrower_fire_<n>[_thick], dynamite_flash_<n>_sec),
    also the number inside a number+unit token (flies_flying_2m -> _<n>m, oasis_vista_6km, shell_4ga, 10mps)."""
    nums = [str(i) for i in range(121)] + ['%02d' % i for i in range(10)]
    for n in eff:
        d, leaf = n.rsplit('/', 1)
        t = leaf.split('_')
        for k, x in enumerate(t):
            m = re.fullmatch(r'(\d+)([a-z]{1,3})?', x)
            if not m:
                continue
            unit = m.group(2) or ''
            base = [y for y in t if y not in ('thick', 'thin', 'fallback')]
            kk = base.index(x) if x in base else None
            if kk is None:
                continue
            a = '_'.join(base[:kk]) + ('_' if kk else '')
            z = unit + ('_' if kk + 1 < len(base) else '') + '_'.join(base[kk + 1:])
            E.product([d + '/' + a], nums, [z + e for e in ('', '_thick', '_thin', '_fallback')])


BS_MODS = ('flipbook lit unlit doublesided double_sided base alpha transparent premultiplied soft distortion emissive mesh '
           'ribbon atlas additive blend simple masked opaque fresnel depth clamp scaled palette space gradient particle '
           'particles new v2 02 01 2 cheap lowres fallback').split()


def gen_baseshader(E, n64):
    """BASESHADER: base shader leaf x 1-2 modifiers in every base_shaders folder."""
    L = [n for n in n64.values() if '/base_shaders/' in n]
    dirs = sorted(set(n.rsplit('/', 1)[0] for n in L))
    ds = [dd + '/' for dd in dirs]
    leaves = [n.rsplit('/', 1)[1] for n in L]
    E.product(ds, leaves, [''] + ['_' + m for m in BS_MODS] + ['_%s_%s' % (m, m2) for m in BS_MODS for m2 in BS_MODS])
    E.product(ds, [m + '_' for m in BS_MODS], leaves)


def gen_damagesev(E, n64):
    """DAMAGESEV: <faction>_damage_<enemy>_<severity> in fac_*/{gore,vehicles,}/."""
    en = collections.defaultdict(set)
    for n in n64.values():
        m = re.match(r'content/(fac_bugs|fac_illuminate|fac_cyborgs|fac_helldivers)/(?:vehicles/)?(?:cha_)?([a-z0-9_]+)/', n)
        if m:
            f = m.group(1).replace('fac_bugs', 'fac_bug')
            en[f].add(m.group(2))
            en[f].update(m.group(2).split('_'))
    pre = {'fac_bug': ['bug'], 'fac_illuminate': ['illuminate', 'il'], 'fac_cyborgs': ['cyborg'],
           'fac_helldivers': ['helldiver', 'vehicle']}
    sev = 'minor severe major moderate critical medium heavy light destroyed'.split()
    for f, es in en.items():
        E.product(['content/effects/%s/%s%s_damage_' % (f, d, p) for p in pre[f] for d in ('gore/', 'vehicles/', '')],
                  es, ['_' + s for s in sev])


def gen_recperm(E):
    """RECPERM: <word>_<record tokens permuted> and <tokens>_<word> in weapon/stratagem folders."""
    import itertools
    recs = set()
    for line in open(os.path.join(CTX, 'owners.tsv'), encoding='utf8'):
        r = line.rstrip('\n').split('\t')[2]
        r = r.split(':', 1)[1].split('#')[0].split('+')[0].rsplit('/', 1)[-1]
        if r.startswith('0x'):
            continue
        if r.startswith('~'):
            r = r.split(':', 1)[-1]
        recs.add(snake(r))
    folders = ['fac_helldivers/stratagems', 'fac_helldivers/weapon/projectiles', 'fac_helldivers/weapon/throwables',
               'fac_helldivers/weapon/support_weapons', 'fac_helldivers/weapon/primary_weapons',
               'fac_helldivers/weapon/sidearm_weapons', 'fac_cyborgs/weapon', 'fac_illuminate/weapon',
               'env_shared/destruction', 'fac_helldivers/hellpod']
    words = ['explosion', 'tracer', 'trail', 'impact', 'muzzleflash', 'smoke', 'thruster', 'projectile', 'flash',
             'shockwave', 'fire', 'sparks']
    seen = set()
    for r in recs:
        ts = [t for t in r.split('_') if t]
        for k in (1, 2, 3):
            for c in itertools.permutations(ts, k):
                seen.add('_'.join(c))
    fs = ['content/effects/%s/' % f for f in folders]
    tails = ('', '_fallback', '_01', '_large', '_small', '_medium')
    E.product(fs, [w + '_' for w in words], seen, tails)    # <word>_<stem>
    E.product(fs, seen, ['_' + w for w in words], tails)    # <stem>_<word>


def gen_lodvar(E, n64):
    """LODVAR: LOD / distance suffixes and size-abbreviation swaps of named effect leaves."""
    sufs = ['_lod_near', '_lod_far', '_lod_mid', '_lod_medium', '_lod_close', '_lod_distant', '_near', '_far', '_lod0',
            '_lod1', '_lod2', '_lod_01', '_lod_02', '_cold', '_cheap', '_distant']
    swaps = [('_med', '_lrg'), ('_med', '_sml'), ('_medium', '_lrg'), ('_small', '_sml'), ('_large', '_lrg'),
             ('_medium', '_med'), ('_lrg', '_huge'), ('_med', '_small'), ('open', 'closed'), ('closed', 'open')]
    for n in n64.values():
        if not n.startswith('content/effects/') or '/textures/' in n or '/materials/' in n:
            continue
        d, leaf = n.rsplit('/', 1)
        b = leaf.replace('_lod_near', '').replace('_lod_far', '')
        for sf in sufs:
            E.line('%s/%s%s' % (d, b, sf))
            E.line('%s/%s%s_fallback' % (d, b, sf))
        for a, c in swaps:
            if a in leaf:
                E.line('%s/%s' % (d, leaf.replace(a, c)))


def gen_ramplut(E, n64):
    """RAMPLUT: effect colour-ramp textures in textures/{ramps,luts,gradients}."""
    c = collections.Counter()
    for n in n64.values():
        if n.startswith('content/effects/textures/') or n.startswith('content/effects/materials/'):
            for t in n.rsplit('/', 1)[1].split('_'):
                if t and not t.isdigit():
                    c[t] += 1
    top = [t for t, _ in c.most_common(400)]
    nums = ['%02d' % i for i in range(1, 11)]
    for d in ('ramps', 'luts', 'gradients'):
        b = 'content/effects/textures/%s/' % d
        E.product([b], top, ('_lut_', '_ramp_', '_gradient_'), nums)
        if d != 'ramps':
            continue
        E.product([b], top[:150], ['_' + c2 for c2 in top[:150]], ['_lut_' + n for n in nums])
        E.product([b], top[:150], ['_lut_' + c2 for c2 in top[:150]], ['_' + n for n in nums])


TEXNUM_SUF = ['', '_nrm', '_data', '_atlas', '_emissive', '_nar', '_nac', '_albedo', '_normal', '_mask', '_alpha', '_npd',
              '_sss', '_pack', '_fallback', '_flipbook']


def gen_texnum(E, n64):
    """TEXNUM: number sweep x texture suffixes of named content/effects leaves (also the number of a
    number+unit token)."""
    seen = set()
    for n in sorted(set(n64.values())):
        if not n.startswith('content/effects/'):
            continue
        d, leaf = n.rsplit('/', 1)
        for sf in TEXNUM_SUF[1:]:
            if leaf.endswith(sf):
                leaf = leaf[:-len(sf)]
                break
        # a number token, or the number of a number+unit token (_2m, _40mm, _12ga: the unit stays in the tail)
        ms = list(re.finditer(r'(?<=_)\d+(?=(?:[a-z]{1,3})?(?:_|$))', leaf))
        stems = set((leaf[:m.start()], leaf[m.end():], len(m.group())) for m in ms)
        if not ms:
            stems.add((leaf + '_', '', 2))
        for a, b, w in sorted(stems):
            if (d, a, b, w) in seen:
                continue
            seen.add((d, a, b, w))
            xs = [x for i in range(41) for x in sorted({str(i).zfill(w) if w > 1 else str(i), '%02d' % i, str(i)})]
            E.product(['%s/%s' % (d, a)], xs, [b + sf for sf in TEXNUM_SUF])


# ---------------------------------------------------------------- S4: shapes from the sibling solve
# The vocabulary-free sibling solve found 15 particle names the rules could not rebuild: a size word
# swapped in a family (destruction_generic_debris_{huge,large,medium}_panely_NN), an ending of a named stem
# (destruction_fern_tree_01_{short,tall} beside destruction_alien_tree_01_{short,tall}), one word put into or swapped in
# a sibling with a long or one-off rest (cyborg_aa_turret_rear_emissive, oil_organic_squirt_looping_large_01,
# ambient_paper_air_falling), and words in no list at all (panely, kill_shot, glove, thrust, inner_explosion_vent).
# The rules below learn their words, sizes, endings and pieces from the named particles of every folder (also the
# particles outside content/effects: content/objectives/obj_illuminate/il_poison_water_temple/waterfall_*), so a new
# word found in one leaf is tried in the other slots, sizes, numbers and sibling stems the next round.
S4_RULES = ('famswap', 'endings', 'xover')
PARTRES = os.path.join(WORK, 'context', 'materials', 'resources.tsv')
SIZE_WORDS = ('tiny small medium large huge huger big giant mini micro short tall long wide narrow thin thick light '
              'heavy med sml lrg').split()


def particle_names(n64, eff):
    """Named particle resources of every folder (by type, from context/materials/resources.tsv), else the effect
    names."""
    ps = set()
    if os.path.exists(PARTRES):
        for line in open(PARTRES, encoding='utf-8'):
            t, _, h = line.rstrip('\n').partition('\t')
            if t == 'particles':
                ps.add(h)
    out = {n64[h] for h in ps if h in n64 and n64[h].startswith('content/') and '/' in n64[h]}
    return sorted(out) if out else list(eff)


def swap_classes(leaves):
    """token -> the tokens it swaps with: tokens seen in the same slot of two leaves that are otherwise equal (any
    folder: destruction_generic_debris_{medium,small}_mix_01, tracer_/thrust_illuminate_wm_turret), all size words for
    a size word, and a token that sits in the size slot of 3+ such families joins the size words (huger)."""
    fam = collections.defaultdict(set)
    for lf in leaves:
        t = lf.split('_')
        for i, x in enumerate(t):
            if x and not x.isdigit():
                fam[(tuple(t[:i]), tuple(t[i + 1:]))].add(x)
    size = set(SIZE_WORDS)
    joins = collections.Counter()
    alt = collections.defaultdict(set)
    for s in fam.values():
        if len(s) < 2:
            continue
        for x in s:
            alt[x] |= s
        if len(s & size) >= 2:
            for x in s - size:
                joins[x] += 1
    size |= {x for x, c in joins.items() if c >= 3}
    for x in size:
        alt[x] |= size
    for x in alt:
        alt[x].discard(x)
    return alt


def gen_famswap(E, n64, eff):
    """FAMSWAP (S4): one token of a named particle leaf swapped for a token learned to share its slot (swap_classes),
    in the leaf's folder; when the leaf ends in a 2-digit number, also with that number 01..05
    (destruction_generic_debris_huge_panely_01 -> _large_panely_01/_02, _medium_panely_01, _small_panely_01;
    destruction_fern_tree_01_short -> _tall; waterfall_top_short_poisoned -> _medium_). ~1M."""
    names = particle_names(n64, eff)
    alt = swap_classes(n.rsplit('/', 1)[1] for n in names)
    for n in names:
        d, leaf = n.rsplit('/', 1)
        t = leaf.split('_')
        for i, x in enumerate(t):
            a = alt.get(x)
            if not a:
                continue
            rest = t[i + 1:]
            rests = ['_'.join([''] + rest)]
            if rest and re.fullmatch(r'\d\d', rest[-1]):
                rests += ['_'.join([''] + rest[:-1] + ['%02d' % k]) for k in range(1, 6)]
            E.product(['%s/%s' % (d, ''.join(y + '_' for y in t[:i]))], sorted(a), sorted(set(rests)))


def ending_classes(names):
    """folder category (last folder name) -> endings (last 1-2 word tokens) of leaves whose stem is another
    named leaf of the same folder or carries 2+ endings there (destruction_alien_tree_01 + _short / _tall)."""
    by = collections.defaultdict(set)
    for n in names:
        d, leaf = n.rsplit('/', 1)
        by[d].add(leaf)
    end = collections.defaultdict(set)
    for d, lfs in by.items():
        stems = collections.defaultdict(set)
        for lf in lfs:
            t = lf.split('_')
            for k in (1, 2):
                if len(t) > k:
                    e = '_'.join(t[-k:])
                    # words only: a number ending is NUMSIB's, and <word>_NN (mix_01, panely_02) is a stem, not an ending
                    if re.fullmatch(r'[a-z]+(_[a-z]+)?', e):
                        stems['_'.join(t[:-k])].add(e)
        for st, es in stems.items():
            if st in lfs or len(es) >= 2:
                end[d.rsplit('/', 1)[1]] |= es
    return end


def gen_endings(E, n64, eff):
    """ENDINGS (S4): every named particle leaf, and its stem without a learned ending, x the endings learned for its
    folder category in any root (planet_forest_primordial/destruction/destruction_fern_tree_01 -> _short, _tall from
    destruction_alien_tree_01_{short,tall}; env_shared/destruction/<x> -> _short / _tall / _small / _fallback ...).
    ~0.3M."""
    names = particle_names(n64, eff)
    end = ending_classes(names)
    for n in names:
        d, leaf = n.rsplit('/', 1)
        es = end.get(d.rsplit('/', 1)[1])
        if not es:
            continue
        t = leaf.split('_')
        stems = {leaf}
        for k in (1, 2):
            if len(t) > k and '_'.join(t[-k:]) in es:
                stems.add('_'.join(t[:-k]))
        E.product(['%s/%s' % (d, s) for s in sorted(stems)], ['_' + e for e in sorted(es)])


def gen_xover(E, n64, eff):
    """XOVER (S4, propagation): within a folder, every leaf beginning (1..n-1 tokens) x every leaf ending of another
    leaf of the folder (cyborg_turret_ + kill_shot_flash, cyborg_siege_engine_turret_ + rear_emissive, thrust_ +
    illuminate_huge, outcast_glove_ + dodge); and across the matching folders of the other roots (same path, other
    fac_* / env_* / planet_* root) the beginnings / endings that hold a rare token (in at most 3 particle leaves:
    panely, glove, kill, thrust) x the other folder's endings / beginnings. ~25M."""
    names = particle_names(n64, eff)
    by = collections.defaultdict(set)
    tokc = collections.Counter()
    for n in names:
        d, leaf = n.rsplit('/', 1)
        by[d].add(leaf)
        tokc.update(set(leaf.split('_')))
    heads, tails = {}, {}
    for d, lfs in by.items():
        h, tl = set(), set()
        for lf in lfs:
            t = lf.split('_')
            for i in range(1, len(t)):
                h.add('_'.join(t[:i]) + '_')
                tl.add('_'.join(t[i:]))
        heads[d], tails[d] = h, tl
        if h and tl:
            E.product([d + '/'], sorted(h), sorted(tl))
    rare = {x for x, c in tokc.items() if c <= 3 and not x.isdigit()}

    def has_rare(p):
        return any(x in rare for x in p.strip('_').split('_'))
    grp = collections.defaultdict(list)
    for d in by:
        p = d.split('/')
        if len(p) >= 4:
            grp[(len(p), tuple(p[3:]))].append(d)
    for ds in grp.values():
        if len(ds) < 2:
            continue
        rh = {d: sorted(x for x in heads[d] if has_rare(x)) for d in ds}
        rt = {d: sorted(x for x in tails[d] if has_rare(x)) for d in ds}
        for d in ds:
            oh = sorted(set(x for o in ds if o != d for x in rh[o]))
            ot = sorted(set(x for o in ds if o != d for x in rt[o]))
            E.product([d + '/'], oh, sorted(tails[d] | set(ot)))
            E.product([d + '/'], sorted(heads[d]), ot)


def lte_parts(n64, eff):
    """Parts of big job T (particle token edit): heads `<dir>/<leaf tokens[:i]>_` (and `<dir>/`) of every named
    particle, words = tokenedit job-1 words (index tokens seen twice + google10k), tails = every rest `_<leaf
    tokens[k:]>` of a named particle leaf that tokenedit's tail list lacks (longer than 3 tokens or ending one leaf
    only), so the leaf's own rest is always there: cyborg_ + aa + _turret_rear_emissive, oil_ + organic +
    _squirt_looping_large_01, ambient_ + paper + _air_falling, destruction_ + fern + _tree_01_short.
    T2: the same heads x tokenedit's dictionary words (words_alpha minus job-1 words) x the particle rests that
    tokenedit's dictionary job (top 60 tails) lacks: fac_illuminate/weapon/ + thrust + _illuminate_wm_turret.
    -> (heads, T words, T tails, T2 words, T2 tails)."""
    import tokenedit
    names = particle_names(n64, eff)
    _, words1, tails1, words2, tails2 = tokenedit.parts(n64.values())
    heads, tails = set(), set()
    for n in names:
        d, leaf = n.rsplit('/', 1)
        t = leaf.split('_')
        for i in range(len(t) + 1):
            heads.add(d + '/' + ''.join(x + '_' for x in t[:i]))
        for k in range(len(t)):
            tails.add('_' + '_'.join(t[k:]))
    return sorted(heads), words1, sorted(tails - set(tails1)), words2, sorted(tails - set(tails2))


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'gen'
    if cmd == 'gen-batch':
        gen_batch(sys.argv[2])
    else:
        {'extract': extract, 'gen': gen, 'big': big}[cmd]()
