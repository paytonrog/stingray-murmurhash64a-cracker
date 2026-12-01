#!/usr/bin/env python3
"""Name rules for UI textures/materials (content/ui/...), driven by the data library's item records.

  python ui.py extract          # data library records -> context/ui/records.json (item word sources per record)
  python ui.py gen              # candidates on stdout (current known names read fresh) -> | hashprobe
  python ui.py gen-batch <file> # the same candidates as products for `namehash batch` (used by gpuloop)
  python ui.py big              # write product part files under patterns/ui/parts and print the commands

UI materials share their name and hash with their diffuse texture (one 3aa8b87e `diffuse_map` slot pointing at the
material's own hash). Their names are item icons; the data library references many of them from named owners:
stratagem `icon` (with debug name, nui loc key, package, type), entity `EncyclopediaEntry.icon` / `Spottable.
marker_icon` / `ShowOnMap.icon` (with unit path, package, audio resource), passive bonus `icon`, galactic presence
`icon`, planet `planet_preview_image`.

Rules (measured on build 26568081):
  STRAT   content/ui/shared/stratagem/icon_strat_hud_ + <category prefix> + <record word variant>.
          Category prefixes: every 0-3 leading-token prefix of the known icon_strat_hud_* names, plus a fixed list
          (offensive_eagle_, offensive_orbital_, support_, ...). Record words: every contiguous run of tokens of
          the stratagem's nui key (nui_stratagem_ / _name stripped), package leaf, type (CamelCase split), debug
          name and payload leaf, each joined with '_' and with '', plus the xaml x:Key words (KEYS below). Seed:
          icon_strat_hud_offensive_eagle_airstrike; 14 hits first run (~0.8M candidates); the STRAT2 product
          (below) added 11 more.
  ITEM    item folders x icon prefixes x word variants of entity records that hold an unresolved icon field (unit
          path / entity path / package / audio leaf). 2 hits (mapicon_<faction>_super_sample_icon) at 82M; kept
          small here: 8 folders (map, misc, crosshair, weapon, shared/map ...) x fixed + learned leading-token
          prefixes (not learned from mission/hud/weapon: 151 weapon icons, owned by WEAPON) x item words x 5 suffixes.
  WEAPON  content/ui/mission/hud/weapon/weapon_<cat>_<word>_icon_hud (cat = primary, sidearm, secondary, support,
          melee, throwable, backpack ...), word = every token run of every known content/ui leaf (joined with '_'
          and '') + item words. Weapon HUD icons = EncyclopediaEntry.icon of the weapon entities. Seed found by the
          wide UI product (weapon_backpack_energy_shield, then weapon_support_antitank_emplacement_hud);
          product runs: 129 hits; 129 of 155 weapon icons named. ~13M candidates for the whole gen, ~10 s.
  SHIP    ship-UI folders x prefixes x ship-owner words (galactic presence, planets, passives, emotes) + xaml key
          words + token runs of the known ship-UI leaves.
  KEYS    x:Key="DataTemplate.Icon.<Type>.<Name>" of the generated_icons xamls (StratagemType 154, EnumType 75,
          PlayerTitleType 62, HelldiverCustomizationPassiveBonus 43, Booster 21 ...): snake_case(<Name>) as words
          for SHIP, LOC and STRAT (Booster.CombatDrugs -> booster/booster_combat_drugs, InputTypePC.KeyArrowDown ->
          input/button_key_arrow_down).
  LOC     localisation word runs (+ key words) in every known content/ui texture folder (learned from the index and
          the build's resource types) x '', icon_, <folder leaf>_ x '', _icon and the folder's own common tails
          (booster _desat, menu_images _section_image, card _1 / _2 ...).
  PASSIVE armour passive icons (30 open hashes, record passive:* .icon; 43704 B textures in ship UI archive
          8bb19e255ed514d5): the 43 HelldiverCustomizationPassiveBonus enum names (passive_icons xaml keys) and the
          game.dll spellings (Armor_Strong_Limbs ...) in the ship / content/ui texture folders x passive prefixes x
          suffixes. Folder and prefix are unknown.
  AMMO    WeaponData.ammo_icon_inner / _outer pairs: content/ui/shared/misc/<x>_inner + <x>_outer (mag_, missile_);
          one open pair fb6b3350a1645aa8 / 728b4020adeaddf6 (24 emplacements) and 4224d081d06ebb2c /
          09650e0b97902380. Vocabulary rule: <x> = every ui word / loc word / item word in shared/misc and the
          neighbouring HUD folders.
          TODO (GPU job): the two hashes of a pair share <x>; a pair-confirmed gpusolve with 1-10 free
          characters before _inner / _outer in content/ui/shared/misc/ (both hashes must hit with the same <x>)
          reaches names no word list holds. Not run from this module (CPU only).
  ICONREF referenced icons (see the ICONREF block): every unnamed content/ui texture / material referenced by a data
          library record or a game.dll table (objective table parsed by layout, rank / title / victory-pose / emote
          tables by a +-0x20 window) -> learned <folder>/<prefix><record word><suffix>. Leave-one-out on 835 named
          referenced icons: 69.5% rebuilt (objective 69%, weapon 90%, stratagem 74%, booster 100%). Context:
          context/ui/icon_refs.json (written by extract; extract_icon_refs alone: ~20 s). ~64M candidates.
  DLLTAB  game.dll item tables (see gen_dlltab).
  XAML    referenced xaml paths, relative Source=, x:Class (see gen_xaml).
Big:
  STRAT2  icon_strat_hud_<66 learned prefixes> x top-20k words x ('' | word | _word) top 20k: 52.8G, 25 hits
          (compound leaves: offensive_orbital_strikeprecision, supportweapon_oneshotantitank,
          support_medicalsupply, offensive_orbital_barragewalking ...).
Learned folders / words ignore old-build mixed-case names (content/ui/shared/temp/Pop-Up ...).
"""
import os as _os, sys as _sys  # noqa: E401
_d = _os.path.dirname(_os.path.abspath(__file__))
while not _os.path.isfile(_os.path.join(_d, 'loop', 'paths.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'loop'))
import paths  # noqa: E402
import glob
import gzip
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import ROOT, WORK, CONTEXT, load_known, Emit, murmur64, record_cache, snapshot_build  # noqa: E402

# ---- one place for build-specific inputs ----
SNAPSHOT = os.environ.get('STINGRAY_SNAPSHOT', paths.SNAPSHOT)
CTX = os.path.join(CONTEXT, 'ui')
PARTS = os.path.join(WORK, 'patterns', 'ui', 'parts')
STRAT = 'content/ui/shared/stratagem/icon_strat_hud_'
STRAT_CATS = ['', 'offensive_', 'offensive_orbital_', 'offensive_eagle_', 'orbital_', 'eagle_', 'mission_',
              'missions_', 'objective_', 'general_', 'supply_', 'consumables_', 'support_', 'support_consumables',
              'supportweapon_', 'support_weapon_', 'supportbackpack_', 'support_backpack_', 'backpack_',
              'defensive_', 'defensive_emplacements_', 'defensive_turrets_', 'vehicle_', 'emplacement_',
              'supportdrone_', 'support_drone_', 'graphic_', 'objective_hud_']  # objective_hud_: mission
# stratagems (objective_hud_sos, _raiseflag, _orbitalflare, _missionreinforcement)
ICON_FIELDS = ('EncyclopediaEntry.icon', 'Spottable.marker_icon', 'ShowOnMap.icon', 'StoryInteractable.icon',
               'ObjectiveCarry.map_icon', 'HellpodRack.map_icon', 'Vehicle.hud_icon_left', 'Vehicle.hud_icon_right',
               'WeaponData.ammo_icon_inner', 'WeaponData.ammo_icon_outer', 'ObjectiveShell.shell_icon',
               'Filmable.~field@28')
ITEM_DIRS = ['content/ui/mission/hud/map', 'content/ui/mission/hud/misc', 'content/ui/shared/misc',
             'content/ui/mission/hud/icon', 'content/ui/shared/objective', 'content/ui/mission/hud/crosshair',
             'content/ui/mission/hud/weapon', 'content/ui/shared/map']
ITEM_PRE = ['', 'icon_', 'mapicon_', 'map_icon_', 'hud_', 'icon_hud_', 'marker_', 'objective_', 'map_', 'crosshair_',
            'weapon_', 'weapon_primary_', 'weapon_secondary_', 'weapon_support_', 'weapon_backpack_',
            'weapon_grenade_', 'icon_combat_walker_']
ITEM_SUF = ['', '_icon', '_hud', '_small', '_large']
WEAPON_DIR = 'content/ui/mission/hud/weapon/'
WEAPON_CATS = ['primary', 'secondary', 'sidearm', 'support', 'melee', 'throwable', 'grenade', 'backpack', 'special',
               'temp', 'stratagem', 'vehicle', 'emplacement', 'mission', 'objective', 'carry', 'pickup', 'consumable',
               'drone', 'turret', 'exosuit', 'mech', 'booster', 'equipment']
WEAPON_SUF = ['_icon_hud', '_hud', '_icon', '']
XAML_SUBDIRS = ['menu', 'popup', 'hud', 'component', 'overlay', 'page', 'widget']
SHIP_DIRS = ['content/ui/ship/menu/shared/galactic_presence', 'content/ui/ship/menu/shared/planet_preview',
             'content/ui/ship/menu/shared/misc', 'content/ui/ship/menu/shared/emote',
             'content/ui/ship/menu/shared/booster', 'content/ui/ship/menu/premium',
             'content/ui/ship/menu/premium/packages', 'content/ui/ship/menu/hologram/difficulty']
SHIP_PRE = ['', 'presence_', 'planet_', 'il_', 'bugs_', 'bots_', 'icon_', 'passive_', 'armor_', 'emote_', 'booster_']
LOC_SKIP = ('content/ui/shared/xaml', 'content/ui/shared/localization', 'content/ui/font', 'content/ui/shared/resources')
GAME_DLL = os.environ.get('HD2_GAME_DLL', os.path.join(os.path.dirname(os.path.abspath(SNAPSHOT)),
                                                       'game-dll-recovery', 'game-reconstructed-mapped.bin'))
LOC_EN = os.path.join(WORK, 'loc_en.json')
PASSIVE_DIRS = ['content/ui/ship/menu/shared/passive', 'content/ui/ship/menu/shared/passives',
                'content/ui/ship/menu/shared/passive_bonus', 'content/ui/ship/menu/shared/perk',
                'content/ui/ship/menu/shared/armor', 'content/ui/ship/menu/armory', 'content/ui/shared/passive',
                'content/ui/shared/passives', 'content/ui/shared/armor']
PASSIVE_PRE = ['', 'icon_', 'passive_', 'icon_passive_', 'passive_icon_', 'passive_bonus_', 'perk_', 'icon_perk_',
               'armor_passive_', 'customization_passive_']
PASSIVE_SUF = ['', '_icon', '_small', '_large', '_desat']
AMMO_DIRS = ['content/ui/shared/misc', 'content/ui/mission/hud/misc', 'content/ui/mission/hud/weapon',
             'content/ui/mission/hud/weapon_function', 'content/ui/mission/hud/crosshair',
             'content/ui/mission/hud/vehicle', 'content/ui/mission/hud/icon', 'content/ui/shared/material']


def sheet_path():
    """The record cache of the snapshot's build (its build.json, else game.json):
    work/hd2/datalib-records/cache/<build>.*.json.gz (newest)."""
    if os.environ.get('HD2_RECORD_CACHE'):
        return os.environ['HD2_RECORD_CACHE']
    return record_cache(snapshot_build(SNAPSHOT), who='ui.py')


def camel(s):
    return re.sub(r'(?<=[a-z0-9])(?=[A-Z])', '_', s).lower()


def variants(toks):
    toks = [t for t in toks if t]
    out, n = set(), len(toks)
    for i in range(n):
        for j in range(i + 1, n + 1):
            t = toks[i:j]
            out.add('_'.join(t))
            out.add(''.join(t))
            if len(t) >= 2:
                out.add(t[0] + '_' + ''.join(t[1:]))
                out.add(''.join(t[:-1]) + '_' + t[-1])
    return out


def leaf_tokens(p):
    return p.rsplit('/', 1)[1].split('_') if isinstance(p, str) and '/' in p else []


def lower_names(n64):
    """The known names without the old-build mixed-case ones (content/ui/shared/temp/Pop-Up ...): what rules learn
    folders, prefixes and words from."""
    return [v for v in n64.values() if v == v.lower()]


# ------------------------------------------------------------------------------------------------ extract
def enum_spellings(family):
    """game.dll spellings of an enum family (Armor -> Armor_Strong_Limbs, Helmet_Base ...), from the binary module's
    string dump (context/binary/game_strings.tsv), if present."""
    fn = os.path.join(CONTEXT, 'binary', 'game_strings.tsv')
    out = set()
    if os.path.exists(fn):
        rx = re.compile(r'%s_[A-Za-z0-9_]+' % re.escape(family))
        for l in open(fn, encoding='utf-8', errors='replace'):
            s = l.rstrip('\n').split('\t', 1)[-1]
            if rx.fullmatch(s):
                out.add(s)
    return sorted(out)


def extract():
    """Word sources per record: stratagems and entity records with an icon field."""
    os.makedirs(CTX, exist_ok=True)
    d = json.load(gzip.open(sheet_path(), 'rt'))
    strat, items = [], []
    for rid, f in d.items():
        if rid.startswith('stratagem:'):
            srcs = []
            for k in ('~after_debug_name', '~after_debug_name@20'):
                v = f.get(k)
                if isinstance(v, str) and v.startswith('nui_'):
                    v = re.sub(r'^nui_(n_)?(stratagem_|weapon_support_|weapon_)?', '', v)
                    srcs.append(re.sub(r'_(name|desc)$', '', v).split('_'))
            srcs.append(leaf_tokens(f.get('package')))
            srcs.append(leaf_tokens(f.get('payload[0]')))
            v = f.get('type')
            if isinstance(v, str) and not v.startswith(('#', '~')):
                srcs.append(camel(v).split('_'))
            v = f.get('debug_name')
            if isinstance(v, str):
                w = [x for x in re.split(r'[^a-z0-9]+', v.lower()) if x]
                srcs += [w, w[1:]]
            strat.append([s for s in srcs if s])
        elif any(isinstance(f.get(k), str) and str(f.get(k)).startswith('0x') for k in ICON_FIELDS):
            srcs = [leaf_tokens(f.get('Unit.unit_path')), leaf_tokens(f.get('LoadoutPackage.package'))]
            if rid.startswith('e:content/'):
                srcs.append(leaf_tokens(rid[2:]))
            a = leaf_tokens(f.get('LoadoutPackage.audio_resource'))
            srcs += [a, a[1:]]
            items.append([s for s in srcs if s])
    # ship-UI owners: galactic presence, planets, armour passives (decoded data library files)
    ship, passive = [], set()
    dec = os.path.join(SNAPSHOT, 'datalib-decoded')

    def load(key):
        fn = [f for f in os.listdir(dec) if key in f]
        return json.load(gzip.open(os.path.join(dec, fn[0]), 'rt')) if fn else []
    for rec in load('generated_galactic_presence_settings'):
        v = rec.get('value', {})
        ship += [v.get('debug_name', '').split('_'), v.get('inherits', '').rsplit('/', 1)[-1].split('_')]
    for rec in load('generated_planet_data'):
        v = rec.get('value', {})
        ship += [v.get('debug_name', '').split('_'), v.get('inherits', '').rsplit('/', 1)[-1].split('_'),
                 ((v.get('region_lowland') or {}).get('name') or '').split('_')]
    for rec in load('generated_customization_passive_bonuses'):
        p = rec.get('value', {}).get('passive_bonus', '')
        m = re.match(r'~passive_bonus_of:([A-Za-z]+)#', p)
        if m:
            # value of an enum family the decoder could not name (Armor#19): take every game.dll spelling of the
            # family (Armor_Strong_Limbs, Armor_Quick_Shot ...); 18 of the 30 open passive icons are of this kind
            names = enum_spellings(m.group(1))
        elif not p.startswith('~'):
            names = [p]
        else:
            names = []
        for x in names:
            passive.add(x)
            ship.append(camel(x).replace('__', '_').split('_'))
    # emote names (emote catalog from the avatar state machine, if present; nothing in this repo writes
    # work/hd2/emotes-catalog/, so without it these words are left out)
    for fn in (os.path.join(paths.WORK, 'emotes-catalog', 'events.tsv'),
               os.path.join(paths.WORK, 'emotes-catalog', 'states.tsv')):
        if os.path.exists(fn):
            rows = open(fn, encoding='utf-8', errors='replace').read().splitlines()
            head = rows[0].split('\t') if rows else []
            for r in rows[1:]:
                p = dict(zip(head, r.split('\t')))
                for k in ('event_name', 'name', 'state_name', 'label'):
                    v = (p.get(k) or '').lower().replace('/', '_').replace(' ', '_')
                    if v:
                        ship.append(v.split('_'))
    ship = [[t for t in s if t] for s in ship if any(s)]
    json.dump({'strat': strat, 'items': items, 'ship': ship, 'passive': sorted(passive)},
              open(os.path.join(CTX, 'records.json'), 'w'))
    print('stratagems', len(strat), 'items', len(items), 'ship owners', len(ship), 'passive names', len(passive),
          file=sys.stderr)
    extract_xaml()
    extract_loc()
    extract_icon_refs(d)


def loc_tokens(t):
    t = re.sub(r'<[^>]*>', '', t).lower().replace("'", '').replace('&', 'and')
    return [x for x in re.split(r'[^a-z0-9]+', t) if x]


def extract_loc():
    """English localisation (games/hd2/datalib_records.load_strings) -> context/ui/loc_words.txt: every token
    run of every text of <= 4 words, joined with '_' and ''. For other modules too."""
    sys.path.insert(0, paths.LOOP)
    import datalib_records as ds
    from pathlib import Path
    S = ds.load_strings(Path(SNAPSHOT))
    W = set()
    for t in S.values():
        c = loc_tokens(t)
        if 0 < len(c) <= 4:
            for i in range(len(c)):
                for j in range(i + 1, len(c) + 1):
                    W.add('_'.join(c[i:j]))
                    W.add(''.join(c[i:j]))
    W = sorted(w for w in W if len(w) < 40)
    open(os.path.join(CTX, 'loc_words.txt'), 'w', encoding='utf-8').write('\n'.join(W) + '\n')
    print('loc strings', len(S), 'loc words', len(W), file=sys.stderr)


def loc_words():
    fn = os.path.join(CTX, 'loc_words.txt')
    if not os.path.exists(fn):
        return []
    return [l.strip() for l in open(fn, encoding='utf-8') if l.strip()]


def texture_folders(n64):
    """Every known content/ui folder that holds a texture or material (resource types from the build snapshot);
    without a snapshot every content/ui folder outside xaml / localization / font / resources. Lower case only."""
    names = [v for v in lower_names(n64) if v.startswith('content/ui/')]
    path = os.path.join(SNAPSHOT, 'resources.tsv.gz')
    dirs = set()
    if os.path.exists(path):
        want = {'%016x' % murmur64('texture'), '%016x' % murmur64('material')}
        ui = {h for h, v in n64.items() if v.startswith('content/ui/') and v == v.lower()}
        with gzip.open(path, 'rt', encoding='utf-8') as f:
            for l in f:
                t, h = l.split('\t', 2)[:2]
                if t in want and h in ui:
                    dirs.add(n64[h].rsplit('/', 1)[0])
    else:
        dirs = {v.rsplit('/', 1)[0] for v in names if not v.startswith(LOC_SKIP)}
    return dirs


def folder_tails(n64, dirs, minc=3, top=6):
    """{folder: its common 1-2 token leaf tails}: _desat (booster), _section_image (menu_images), _1/_2 (card)."""
    import collections
    c = collections.defaultdict(collections.Counter)
    for v in lower_names(n64):
        d, _, b = v.rpartition('/')
        if d in dirs:
            t = b.split('_')
            for k in (1, 2):
                if len(t) > k:
                    c[d]['_' + '_'.join(t[-k:])] += 1
    return {d: [s for s, n in c[d].most_common(top) if n >= minc] for d in dirs}


def gen_loc(E, n64, keyw=()):
    """LOC rule: localisation word runs (+ xaml key words) in every known content/ui texture folder x '', icon_,
    <leaf>_ x '', _icon and the folder's own tails. Found objective_cargo_truck, booster_integrated_extinguishers,
    emote_high_five, misc/equipped_icon ..."""
    W = set(loc_words())
    for k in keyw:
        W.update((k, k.replace('_', '')))
    if not W:
        return
    W = sorted(W)
    dirs = texture_folders(n64) | set(SHIP_DIRS) | set(ITEM_DIRS)
    tails = folder_tails(n64, dirs)
    for d in sorted(dirs):
        leaf = d.rsplit('/', 1)[1]
        suf = sorted({'', '_icon'} | set(tails.get(d, [])))
        E.product([d + '/' + p for p in ('', 'icon_', leaf + '_')], W, suf)


def extract_xaml():
    """Dump every xaml resource (16-byte header + UTF-8 Noesis XAML text, filediver stingray/xaml) and write
    context/ui/xaml_refs.tsv: kind<TAB>xaml hash<TAB>value, kind = path (/testament;component/<p>), rel (relative
    Source=), class (x:Class), key (x:Key / x:Name)."""
    from common import reslist, resdump
    out = os.path.join(CTX, 'xaml')
    resdump(reslist(['46bc82aae9ae0565']), out)
    rows = set()
    for f in os.listdir(out):
        h = f.split('.')[0]
        s = open(os.path.join(out, f), 'rb').read()[16:].decode('utf-8', 'replace')
        for m in re.finditer(r'"/?[A-Za-z0-9_]+;component/([^"#]+?)(?:#[^"]*)?"', s):
            rows.add(('path', h, m.group(1)))
        for m in re.finditer(r'(?:Source|ImageSource|UriSource)="([^";]+\.(?:png|xaml|jpg|tga|dds))"', s):
            rows.add(('rel', h, m.group(1)))
        for m in re.finditer(r'x:Class="([^"]+)"', s):
            rows.add(('class', h, m.group(1)))
        for m in re.finditer(r'x:(?:Key|Name)="([^"]+)"', s):
            rows.add(('key', h, m.group(1)))
    with open(os.path.join(CTX, 'xaml_refs.tsv'), 'w', encoding='utf-8') as fo:
        for r in sorted(rows):
            fo.write('\t'.join(r) + '\n')
    print('xaml', len(os.listdir(out)), 'refs', len(rows), file=sys.stderr)


def snake(c):
    return re.sub(r'(?<=[a-z0-9])(?=[A-Z])', '_', c).lower().replace('.', '_')


def xaml_rows():
    fn = os.path.join(CTX, 'xaml_refs.tsv')
    if not os.path.exists(fn):
        return []
    return [l.rstrip('\n').split('\t') for l in open(fn, encoding='utf-8') if l.count('\t') == 2]


def key_words(rows=None, types=None):
    """snake_case last segments of the x:Key="DataTemplate.Icon.<Type>.<Name>" rows (generated_icons xamls):
    Booster.CombatDrugs -> combat_drugs, EnumType.MissionIconAntiair -> mission_icon_antiair. `types` limits <Type>."""
    out = set()
    for kind, h, val in (rows if rows is not None else xaml_rows()):
        if kind != 'key' or not val.startswith('DataTemplate.Icon.'):
            continue
        t = val.split('.')
        if types and (len(t) < 4 or t[2] not in types):
            continue
        w = snake(t[-1])
        if w and w != 'count' and re.fullmatch(r'[a-z0-9_]+', w):
            out.add(w)
    return sorted(out)


def gen_xaml(E, n64):
    """XAML rule: referenced paths (content/ui/<p> minus extension), relative Source= paths against the referring
    xaml's folder, x:Class ui.MenuMain -> content/ui/shared/xaml/{menu,popup,hud,..}/menu_main (25 hits)."""
    rows = xaml_rows()
    if not rows:
        return
    out = set()
    xdirs = {'content/ui/shared/xaml/' + d for d in XAML_SUBDIRS} | {'content/ui/shared/xaml'}
    for v in lower_names(n64):
        if v.startswith('content/ui/shared/xaml/') or v.startswith('content/ui/shared/resources/'):
            xdirs.add(v.rsplit('/', 1)[0])
    for kind, h, val in rows:
        if kind == 'path':
            b = re.sub(r'\.[A-Za-z0-9]+$', '', val)
            out |= {'content/ui/' + b, 'content/ui/' + b.lower()}
        elif kind == 'rel' and h in n64:
            out.add(n64[h].rsplit('/', 1)[0] + '/' + re.sub(r'\.[A-Za-z0-9]+$', '', val))
        elif kind == 'class':
            w = snake(val.split('.')[-1])
            out |= {d + '/' + w for d in xdirs}
    E.lines(sorted(out))


def records():
    return json.load(open(os.path.join(CTX, 'records.json')))


def strat_prefixes(n64):
    P = {STRAT + c for c in STRAT_CATS}
    for v in lower_names(n64):
        if v.startswith(STRAT):
            t = v[len(STRAT):].split('_')
            for i in range(0, min(3, len(t) - 1) + 1):
                P.add(STRAT + ''.join(x + '_' for x in t[:i]))
    return sorted(P)


# ------------------------------------------------------------------------------------------------ rules
def gen_strat(E, n64, R, keyw=()):
    W = set()
    for srcs in R['strat']:
        for s in srcs:
            W |= variants(s)
    for k in keyw:
        W |= variants(k.split('_'))
    E.product(strat_prefixes(n64), sorted(W))


def item_prefixes(n64):
    """fixed prefixes + every 0-3 leading-token prefix of the known names in ITEM_DIRS (not learned from
    mission/hud/weapon: its 151 weapon icons gave ~400 weapon_* prefixes, 13M candidates a round, no hit)"""
    P = {f'{d}/{p}' for d in ITEM_DIRS for p in ITEM_PRE}
    dirs = set(ITEM_DIRS) - {WEAPON_DIR.rstrip('/')}
    for v in lower_names(n64):
        d, _, b = v.rpartition('/')
        if d in dirs:
            t = b.split('_')
            for i in range(1, min(3, len(t) - 1) + 1):
                P.add(d + '/' + ''.join(x + '_' for x in t[:i]))
    return sorted(P)


def gen_strat_perm(E, n64, R):
    """word-order permutations (1-4 tokens, joined with '' and '_') of each stratagem's own tokens behind the
    fixed category prefixes: strikeprecision, strike120mmhe, airtoairmissiles, barragewalking"""
    import itertools
    out = set()
    for srcs in R['strat']:
        toks = []
        for s in srcs:
            for t in s:
                if t not in toks and len(t) < 15:
                    toks.append(t)
        toks = toks[:9]
        for r in range(1, 5):
            for p in itertools.permutations(toks, r):
                out.add(''.join(p))
                out.add('_'.join(p))
    E.product([STRAT + c for c in STRAT_CATS], sorted(out))


def item_words(R):
    W = set()
    for srcs in R['items']:
        for s in srcs:
            W |= variants(s)
    return W


def gen_item(E, n64, R):
    E.product(item_prefixes(n64), sorted(item_words(R)), ITEM_SUF)


def ui_words(n64, R):
    """every contiguous token run (joined with '_' and with '') of every known content/ui leaf + item words"""
    W = set()
    for v in lower_names(n64):
        if v.startswith('content/ui/'):
            t = v.rsplit('/', 1)[1].split('_')
            for i in range(len(t)):
                for j in range(i + 1, len(t) + 1):
                    W.add('_'.join(t[i:j]))
                    W.add(''.join(t[i:j]))
    for srcs in R['items'] + R['strat']:
        for s in srcs:
            W |= variants(s)
    return sorted(w for w in W if w and len(w) < 50)


def gen_weapon(E, n64, R, W=None):
    pre = [WEAPON_DIR + 'weapon_'] + [WEAPON_DIR + 'weapon_' + c + '_' for c in WEAPON_CATS]
    E.product(pre, W if W is not None else ui_words(n64, R), WEAPON_SUF)


def gen_ship(E, n64, R, keyw=()):
    """ship-UI folders (fixed + every known content/ui/ship/ folder) x fixed + learned prefixes x ship-owner word
    variants + xaml key word variants (+ every token run of known ship-UI leaves)"""
    names = lower_names(n64)
    dirs = set(SHIP_DIRS)
    for v in names:
        if v.startswith('content/ui/ship/'):
            dirs.add(v.rsplit('/', 1)[0])
    P = {f'{d}/{p}' for d in dirs for p in SHIP_PRE}
    W = set()
    for s in R.get('ship', []):
        W |= variants(s)
    for k in keyw:
        W |= variants(k.split('_'))
    for v in names:
        d, _, b = v.rpartition('/')
        if d in dirs:
            t = b.split('_')
            for i in range(1, min(3, len(t) - 1) + 1):
                P.add(d + '/' + ''.join(x + '_' for x in t[:i]))
            for i in range(len(t)):
                for j in range(i + 1, len(t) + 1):
                    W.add('_'.join(t[i:j]))
    E.product(sorted(P), sorted(w for w in W if w))


def passive_words(R, rows=None):
    """the 43 HelldiverCustomizationPassiveBonus enum names (xaml keys: ArmorBattleHardened) and the game.dll /
    data library spellings (Armor_Strong_Limbs) -> lower-case word variants (armor_battle_hardened,
    battlehardened, armor_battlehardened ...)"""
    names = set(R.get('passive', [])) | set(enum_spellings('Armor')) | set(enum_spellings('Helmet'))
    for kind, h, val in (rows if rows is not None else xaml_rows()):
        if kind == 'key' and val.startswith('DataTemplate.Icon.HelldiverCustomizationPassiveBonus.'):
            x = val.rsplit('.', 1)[1]
            if x != 'Count':
                names.add(x)
    W = set()
    for x in names:
        W.add(x.lower())
        W |= variants([t for t in camel(x).split('_') if t])
    return sorted(W)


def gen_passive(E, n64, R):
    """PASSIVE: armour passive icons. Folders: ship UI + every content/ui texture folder + guessed passive folders."""
    W = passive_words(R)
    if not W:
        return
    dirs = set(PASSIVE_DIRS) | set(SHIP_DIRS) | texture_folders(n64)
    for v in lower_names(n64):
        if v.startswith('content/ui/ship/'):
            dirs.add(v.rsplit('/', 1)[0])
    E.product([d + '/' + p for d in sorted(dirs) for p in PASSIVE_PRE], W, PASSIVE_SUF)


def gen_ammo(E, n64, R, W=None):
    """AMMO: <x>_inner / <x>_outer in content/ui/shared/misc and the neighbouring HUD folders, <x> = ui words +
    loc words (+ item words, inside ui_words). The pair confirmation (both hashes, same <x>) is left to the hits."""
    words = set(W if W is not None else ui_words(n64, R)) | set(loc_words())
    E.product([d + '/' for d in AMMO_DIRS], sorted(words), ['_inner', '_outer'])


# ------------------------------------------------------------------------------------------------ ICONREF
# Which record references an icon tells what the icon shows: content/ui/shared/objective/carry_flag_s is the
# EncyclopediaEntry.icon of the entity whose loc name is "Flag" (unit carry_flag_01). extract_icon_refs() collects,
# for every content/ui texture / material hash (named or not) referenced by a data library record (sheet + decoded
# tables) or by a game.dll table (objective table: debug name, entity, loc name, icon, target unit; other tables:
# loc strings / debug strings / known paths within +-0x20 bytes), the record's identity: loc names, own and related
# paths, enum values and sibling icons -> context/ui/icon_refs.json. gen_iconref() learns, from the refs whose icon
# is named now, how a leaf decomposes into <prefix><record word><suffix> per folder, then emits for every unnamed
# referenced icon: candidate folders (folders of named icons in the same table field, of named textures of the same
# size class and archive, and of named sibling icons) x that folder's learned prefixes (+ verb inserts) x the
# record's word variants x the folder's learned suffixes.
ICONREF_LOCKEY = re.compile(r'(^|[._@])((loc_)?name(_loc|_upper|_cased|_short|_short_upper|_plural)?|map_name|'
                            r'loc_name\w*|title\w*|planet_name_loc|collection_type_\w*name)$', re.I)
ICONREF_PATHKEY = re.compile(r'unit_path|package|payload|inherits|entity|target|resource_id', re.I)
ICONREF_ENUMKEY = re.compile(r'(^|[.])(type|category|race|passive_bonus|debug_name|faction|name)$', re.I)
ICONREF_ARTICLES = {'the', 'of', 'a', 'an', 'to', 'for', 'and', 'with', 'in', 'on', 'via', 'at'}
ICONREF_FACTION = {'bug', 'bugs', 'cy', 'cyborg', 'cyborgs', 'il', 'illuminate', 'gen', 'se', 'tcs', 'cha', 'obj',
                   'objective', 'fac', 'env', 'automaton', 'automatons', 'terminid', 'terminids'}
ICONREF_ABBR = {'cyborg': 'cy', 'cyborgs': 'cy', 'automaton': 'cy', 'automatons': 'bot', 'illuminate': 'il',
                'terminid': 'bug', 'terminids': 'bugs', 'general': 'gen', 'super': 'se', 'lieutenant': 'lt',
                'bot': 'cy', 'bots': 'cy', 'bug': 'bugs', 'bugs': 'bug'}
ICONREF_VERBS = ['kill', 'destroy', 'eliminate', 'assassinate', 'carry', 'raise', 'collect', 'retrieve', 'defend',
                 'extract', 'steal', 'secure', 'upload', 'deploy', 'activate', 'capture', 'hack', 'clear',
                 'investigate', 'disable', 'protect', 'escort', 'launch', 'purge', 'raze', 'sabotage', 'recover']
ICONREF_TAGS = ['bug', 'bugs', 'cy', 'cyborg', 'bot', 'il', 'gen', 'se', 'tcs']   # objective_<tag>_<x>
ICONREF_SUF = ['', '_s', '_icon', '_hud', '_icon_hud', '_small', '_large', '_desat', '_01']
ICONREF_MAXW = 6000     # word variants per record (longest records: many loc strings)
# folders for referenced icons with no named icon in their field / size class / record (the game.dll rank table:
# 37 rank icons of 10936 / 12776 / 13032 / 13680 B and the player-title table: 23 x 27360 + 23 x 196656 B, all in
# the shared UI archive 6a3eecfddce28fe8, none named)
ICONREF_GUESS_DIRS = [b + d for b in ('content/ui/shared/', 'content/ui/ship/menu/shared/')
                      for d in ('rank', 'ranks', 'title', 'titles', 'player_title', 'player_titles', 'playertitle',
                                'progression', 'level', 'levels', 'player_card', 'profile')]


def _dll_image():
    return open(GAME_DLL, 'rb').read() if os.path.exists(GAME_DLL) else None


def extract_icon_refs(sheet=None):
    """context/ui/icon_refs.json: every content/ui texture / material hash referenced from a data library record or a
    game.dll table, with what identifies the record (see the ICONREF block above)."""
    import collections
    import struct
    n64, _ = load_known()
    loc = json.load(open(LOC_EN, encoding='utf-8')) if os.path.exists(LOC_EN) else {}
    tex, mat = '%016x' % murmur64('texture'), '%016x' % murmur64('material')
    res = {}
    with gzip.open(os.path.join(SNAPSHOT, 'resources.tsv.gz'), 'rt', encoding='utf-8') as f:
        next(f)
        for l in f:
            p = l.rstrip('\n').split('\t')
            if p[0] == tex:
                res.setdefault(p[1], {})['tex'] = (int(p[7]), p[8])
            elif p[0] == mat:
                res.setdefault(p[1], {})['mat'] = p[8]
    arcn = collections.defaultdict(collections.Counter)
    for h, r in res.items():
        if 'tex' in r and h in n64:
            for a in r['tex'][1].split(','):
                arcn[a]['ui' if n64[h].startswith('content/ui/') else 'other'] += 1
    ui_arcs = {a for a, c in arcn.items() if c['ui'] >= 3 and c['ui'] >= c['other']}

    def is_ui(h):
        r = res.get(h)
        if not r:
            return False
        if h in n64:
            return n64[h].startswith('content/ui/')
        arcs = set((r.get('tex') or (0, ''))[1].split(',')) | set((r.get('mat') or '').split(','))
        return bool(arcs & ui_arcs)

    hexrx = re.compile(r'0x([0-9a-f]{16})')

    def as_hash(v):
        if isinstance(v, str):
            m = hexrx.fullmatch(v)
            if m:
                return m.group(1)
            if v.startswith('content/'):
                return '%016x' % murmur64(v)
        elif isinstance(v, int) and v >= 1 << 32:
            return '%016x' % (v & 0xffffffffffffffff)
        return None

    def flat(o, pre=''):
        if isinstance(o, dict):
            for k, v in o.items():
                yield from flat(v, pre + '.' + str(k) if pre else str(k))
        elif isinstance(o, list):
            for i, v in enumerate(o):
                yield from flat(v, '%s[%d]' % (pre, i))
        else:
            yield pre, o

    refs = []

    def add(src, rid, fields):
        fields = list(fields)
        hits = [(k, as_hash(v)) for k, v in fields]
        hits = [(k, h) for k, h in hits if h and is_ui(h)]
        if not hits:
            return
        w = {'loc': set(), 'own': set(), 'paths': set(), 'enums': set()}
        m = hexrx.search(rid)
        if rid.startswith('e:content/'):
            w['own'].add(rid[2:])
        elif m and m.group(1) in n64:
            w['own'].add(n64[m.group(1)])
        sib = set()
        for k, v in fields:
            leafk = re.sub(r'\[\d+\]', '', k)
            if isinstance(v, int) and 0 < v < 1 << 32 and ICONREF_LOCKEY.search(leafk) and '%08x' % v in loc:
                w['loc'].add(loc['%08x' % v])
                continue
            h = as_hash(v)
            if h:
                if is_ui(h):
                    sib.add(h)
                elif h in n64 and ICONREF_PATHKEY.search(leafk):
                    w['paths' if 'unit_path' not in leafk else 'own'].add(n64[h])
                continue
            if isinstance(v, str) and v and not v.startswith(('#', '0x', '~')) and len(v) < 80 and \
                    ICONREF_ENUMKEY.search(leafk) and v not in ('None', 'Invalid'):
                (w['own'] if leafk.endswith('debug_name') else w['enums']).add(v)
        w = {k: sorted(v) for k, v in w.items() if v}
        for k, h in hits:
            refs.append({'hash': h, 'src': src, 'field': re.sub(r'\[\d+\]', '[]', k), 'rid': rid[:120],
                         'words': w, 'sib': sorted(sib - {h})})

    # 1. data library sheet (entities, stratagems, passives ...) and every decoded table
    if sheet is None:
        sheet = json.load(gzip.open(sheet_path(), 'rt'))
    for rid, f in sheet.items():
        add('sheet:' + rid.split(':', 1)[0], rid, f.items())
    dec = os.path.join(SNAPSHOT, 'datalib-decoded')
    for fn in sorted(glob.glob(os.path.join(dec, '*.json.gz'))):
        tab = os.path.basename(fn).split('.')[0].replace('generated_', '')
        if tab in ('entities', 'entity_deltas'):
            continue   # in the sheet, one record per entity
        data = json.load(gzip.open(fn, 'rt'))
        for i, top in enumerate(data if isinstance(data, list) else [data]):
            v = top.get('value', top) if isinstance(top, dict) else top
            subs = None
            if isinstance(v, dict):
                for key in ('items', 'settings', 'entries'):
                    if isinstance(v.get(key), list) and v[key] and all(isinstance(x, dict) for x in v[key]):
                        subs = v[key]
                        break
            for j, x in enumerate(subs if subs else [v]):
                add('dl:' + tab, '%s[%d][%d]' % (tab, i, j), flat(x))
    # 2. game.dll: the objective table (pointer to "Objective_<x>" at +8, stride 0xa0) and a window around every
    # other reference
    img = _dll_image()
    if img is not None:
        base = 0x180000000
        uiq = {int(h, 16): h for h in res if is_ui(h)}
        knq = {int(h, 16): v for h, v in n64.items()}
        q64 = lambda o: struct.unpack_from('<Q', img, o)[0]  # noqa: E731
        d32 = lambda o: struct.unpack_from('<I', img, o)[0]  # noqa: E731

        def cstr(q):
            o = q - base
            if not (0 <= o < len(img)):
                return None
            e = img.find(b'\0', o, o + 120)
            s = img[o:e]
            return s.decode() if len(s) >= 3 and all(32 <= c < 127 for c in s) else None
        done = set()
        for m in re.finditer(rb'\0(Objective_[A-Za-z0-9_]+)\0', img):
            ptr = struct.pack('<Q', base + m.start(1))
            a = img.find(ptr)
            while a >= 0:
                b = a - 8
                icon = q64(b + 0x40)
                if a % 8 == 0 and (icon in uiq or icon == 0):
                    w = {'own': [m.group(1).decode()]}
                    w['loc'] = sorted({loc[k] for k in ('%08x' % d32(b + 0x34), '%08x' % d32(b + 0x38)) if k in loc})
                    w['paths'] = sorted({knq[q] for q in (q64(b + 0x18), q64(b + 0x58), q64(b + 0x60)) if q in knq})
                    w = {k: v for k, v in w.items() if v}
                    if icon:
                        refs.append({'hash': uiq[icon], 'src': 'dll:objective', 'field': 'icon',
                                     'rid': 'dll %x %s' % (b, m.group(1).decode()), 'words': w, 'sib': []})
                        done.add(b + 0x40)
                a = img.find(ptr, a + 1)
        lo = 0x1f99000
        mv = memoryview(img)[lo:lo + (len(img) - lo) // 8 * 8].cast('Q')
        for i, q in enumerate(mv):
            if q not in uiq:
                continue
            a = lo + 8 * i
            if a in done:
                continue
            w = {'loc': set(), 'own': set(), 'paths': set()}
            sib = set()
            # loc ids: the ones in the 0x18 bytes before the hash when there are any (rank / title / victory pose /
            # emote tables keep the record's loc name right there), else every one in the window
            near = {loc['%08x' % d32(o)] for o in range(a - 0x18, a, 4) if '%08x' % d32(o) in loc and d32(o)}
            w['loc'] = near
            for o in range(a - 0x20, a + 0x28, 4):
                x = d32(o)
                if not near and x and '%08x' % x in loc:
                    w['loc'].add(loc['%08x' % x])
                if o % 8 or o == a:
                    continue
                y = q64(o)
                if y in uiq:
                    sib.add(uiq[y])
                elif y in knq:
                    w['paths'].add(knq[y])
                elif base <= y < base + len(img):
                    s = cstr(y)
                    if s and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{2,60}', s):
                        w['own'].add(s)
            w = {k: sorted(v) for k, v in w.items() if v}
            refs.append({'hash': uiq[q], 'src': 'dll:%x' % (a >> 12 << 12), 'field': 'window',
                         'rid': 'dll %x' % a, 'words': w, 'sib': sorted(sib - {uiq[q]})})
    for r in refs:
        t = res[r['hash']].get('tex')
        r['size'], r['arc'] = (t[0], t[1].split(',')[0]) if t else (0, res[r['hash']].get('mat', '').split(',')[0])
    json.dump({'refs': refs}, open(os.path.join(CTX, 'icon_refs.json'), 'w', encoding='utf-8'))
    hs = {r['hash'] for r in refs}
    print('icon refs', len(refs), 'hashes', len(hs), 'unnamed', len([h for h in hs if h not in n64]),
          file=sys.stderr)


def icon_refs():
    fn = os.path.join(CTX, 'icon_refs.json')
    return json.load(open(fn, encoding='utf-8'))['refs'] if os.path.exists(fn) else []


def _joins(r):
    """every '_' / '' separator pattern of a token run of <= 4 tokens (assault_rifle_patriot -> assaultrifle_patriot
    ...), '_' and '' only for longer runs"""
    if len(r) > 4:
        return {'_'.join(r), ''.join(r)}
    out = set()
    for m in range(1 << (len(r) - 1)):
        s = r[0]
        for k, t in enumerate(r[1:]):
            s += ('_' if m >> k & 1 else '') + t
        out.add(s)
    return out


def _runs(toks, out, maxlen=5):
    toks = [t for t in toks if t][:10]
    for i in range(len(toks)):
        for j in range(i + 1, min(len(toks), i + maxlen) + 1):
            r = toks[i:j]
            out |= _joins(r)
            last = r[-1]
            if len(last) > 2 and not last.isdigit():
                pl = last[:-1] if last.endswith('s') else last + 's'
                out |= _joins(r[:-1] + [pl])


def iconref_words(ref, n64):
    """Word variants of a referencing record: token runs of its loc names (with and without articles), of its own
    and related path leaves / debug names (with and without faction tokens, trailing numbers, cha_/obj_ heads,
    faction words abbreviated), of its enum values (CamelCase split) and of its named sibling icons' leaves."""
    W = set()
    w = ref.get('words', {})
    for s in w.get('loc', []):
        t = loc_tokens(s)
        _runs(t, W)
        _runs([x for x in t if x not in ICONREF_ARTICLES], W)
    for p in w.get('own', []) + w.get('paths', []):
        leaf = p.rsplit('/', 1)[-1]
        t = [x for x in camel(leaf).lower().replace('-', '_').split('_') if x]
        if t and t[0] == 'objective':
            t = t[1:]
        for tt in (t, [x for x in t if not x.isdigit()], [x for x in t if x not in ICONREF_FACTION],
                   [ICONREF_ABBR.get(x, x) for x in t]):
            _runs(tt, W)
    for e in w.get('enums', []):
        _runs([x for x in camel(e).replace('.', '_').split('_') if x], W)
    for h in ref.get('sib', []):
        v = n64.get(h)
        if v and v.startswith('content/ui/'):
            _runs(v.rsplit('/', 1)[1].split('_'), W, 3)
    W = sorted((x for x in W if x and len(x) < 48 and re.fullmatch(r'[a-z0-9_]+', x)), key=len)
    return W[:ICONREF_MAXW]


def iconref_decompose(leaf, W):
    """Every split of a named icon leaf into (<prefix>, <record word>, <suffix>): prefix '' or ending in '_', suffix
    '' or starting with '_', record word in W."""
    cuts = [0] + [i + 1 for i, c in enumerate(leaf) if c == '_']
    ends = [len(leaf)] + [i for i, c in enumerate(leaf) if c == '_']
    return [(leaf[:i], leaf[i:j], leaf[j:]) for i in cuts for j in ends if j > i and leaf[i:j] in W]


_SIZE_FOLDERS = {}


def size_class_folders(n64):
    """{(size_gpu, archive): Counter of folders} over every named content/ui texture of the build snapshot."""
    import collections
    if _SIZE_FOLDERS:
        return _SIZE_FOLDERS
    tex = '%016x' % murmur64('texture')
    path = os.path.join(SNAPSHOT, 'resources.tsv.gz')
    if os.path.exists(path):
        with gzip.open(path, 'rt', encoding='utf-8') as f:
            next(f)
            for l in f:
                p = l.rstrip('\n').split('\t')
                v = n64.get(p[1])
                if p[0] == tex and v and v.startswith('content/ui/') and v == v.lower():
                    _SIZE_FOLDERS.setdefault((int(p[7]), p[8].split(',')[0]), collections.Counter())[
                        v.rsplit('/', 1)[0]] += 1
    return _SIZE_FOLDERS


def iconref_model(refs, n64, words=None):
    """Learned from the refs whose icon is named now. Returns (decs, chosen, pre, suf, fk): decs = hash -> (folder,
    every (prefix, word, suffix) split over all its records); chosen = hash -> the split whose prefix and suffix are
    the most shared among all named icons of the folder (ties: longest word); pre / suf = per folder Counters of the
    chosen prefixes / suffixes; fk = per table field Counter of icon folders. `words` caches iconref_words per ref."""
    import collections
    words = words if words is not None else {}
    decs, fk = {}, collections.defaultdict(collections.Counter)
    for i, r in enumerate(refs):
        v = n64.get(r['hash'])
        if not v or not v.startswith('content/ui/') or v != v.lower():
            continue
        folder, leaf = v.rsplit('/', 1)
        fk[r['src'] + ':' + r['field']][folder] += 1
        if i not in words:
            words[i] = set(iconref_words(r, n64))
        decs.setdefault(r['hash'], (folder, set()))[1].update(iconref_decompose(leaf, words[i]))
    allp, alls = collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter)
    for h, (folder, ds) in decs.items():
        for p in {d[0] for d in ds}:
            allp[folder][p] += 1
        for s in {d[2] for d in ds}:
            alls[folder][s] += 1
    chosen, pre, suf = {}, collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter)
    for h, (folder, ds) in decs.items():
        if ds:
            d = max(ds, key=lambda d: (allp[folder][d[0]] + alls[folder][d[2]], len(d[1]), d))
            chosen[h] = d
            pre[folder][d[0]] += 1
            suf[folder][d[2]] += 1
    return decs, chosen, pre, suf, fk


def iconref_folders(r, n64, fk, sizes, top=3, exclude=None):
    """Candidate folders of a referenced icon: top folders of named icons of the same table field and of named
    textures of the same size class / archive, plus folders of its named sibling icons. `exclude`: a folder count to
    take off (leave-one-out)."""
    import collections
    out = []
    for c in (fk.get(r['src'] + ':' + r['field']), sizes.get((r.get('size'), r.get('arc')))):
        if not c:
            continue
        c = c.copy()
        if exclude:
            c[exclude] -= 1
        out += [d for d, n in c.most_common(top) if n > 0]
    for h in r.get('sib', []):
        v = n64.get(h)
        if v and v.startswith('content/ui/') and v == v.lower():
            out.append(v.rsplit('/', 1)[0])
    if not out:
        # no named icon of this field / size class / record (rank and player-title icons): the archive's top folders
        # and the guessed folders
        arc = collections.Counter()
        for (sz, a), c in sizes.items():
            if a == r.get('arc'):
                arc.update(c)
        out = [d for d, n in arc.most_common(top)] + ICONREF_GUESS_DIRS
    return list(dict.fromkeys(out))[:max(2 * top + 3, len(out))]


def iconref_affixes(folder, pre, suf):
    """A folder's prefixes: learned ones, + '' and the learned one-token heads used >= 2 times followed by a verb or
    a faction tag (objective_kill_, objective_cy_) or by a short tag + a short verb (objective_cy_destroy_). Suffixes:
    learned >= 2 times in the folder or in >= 2 folders, + ICONREF_SUF."""
    import collections
    c = pre.get(folder, {})
    P = {p for p, n in c.items() if n > 0} | {''}
    if not any(n > 0 for n in c.values()):     # a folder with no learned icon (guessed / archive fallback)
        leaf = folder.rsplit('/', 1)[1]
        P |= {'icon_', leaf + '_', leaf.rstrip('s') + '_', 'icon_' + leaf.rstrip('s') + '_'}
    vt = set(ICONREF_VERBS + ICONREF_TAGS)
    if any(vt & set(p.split('_')) for p, n in c.items() if n > 0):   # only where named icons show the pattern
        heads = {p for p, n in c.items() if n >= 2 and p.count('_') <= 1}
        P |= {h + v + '_' for h in heads for v in ICONREF_VERBS + ICONREF_TAGS}
        P |= {h + t + '_' + v + '_' for h in heads for t in ('bug', 'cy', 'il', 'gen') for v in ICONREF_VERBS[:12]}
    nf = collections.Counter(s for f, c2 in suf.items() for s, n in c2.items() if n > 0)
    S = {s for s, n in suf.get(folder, {}).items() if n >= 2} | {s for s, n in nf.items() if n >= 2} | set(ICONREF_SUF)
    return sorted(P), sorted(S)


def gen_iconref(E, n64, refs=None):
    """ICONREF rule: candidates for every unnamed content/ui icon referenced by a record (see the block above)."""
    refs = refs if refs is not None else icon_refs()
    if not refs:
        return
    words = {}
    decs, chosen, pre, suf, fk = iconref_model(refs, n64, words)
    sizes = size_class_folders(n64)
    groups = {}     # one product per (unnamed hash, folder): its records' words only
    for i, r in enumerate(refs):
        if r['hash'] in n64:
            continue
        W = iconref_words(r, n64)
        if not W:
            continue
        for d in iconref_folders(r, n64, fk, sizes):
            groups.setdefault((r['hash'], d), set()).update(W)
    aff = {}
    for (h, d) in sorted(groups):
        if d not in aff:
            aff[d] = iconref_affixes(d, pre, suf)
        P, S = aff[d]
        E.product([d + '/' + p for p in P], sorted(groups[(h, d)]), S)


def gen_dlltab(E, n64):
    """DLLTAB rule: game.dll tables of item records hold the icon hash next to the loc name and
    often thin32(leaf) (emote records: thin32('emote_<x>'); boosters: thin32('booster_<x>'); comms: thin32 'comm_<x>').
    Families found that way: input/axis_{left,right}_stick[_udlr|_lr|_ud|_r|_l|_u|_d], input/axis_mouse_{movement,
    wheel}[...], mission/hud/wheel/comms/comms_<x>, ship/menu/shared/emote/emote_<x> (handshake_engineer, handshake_
    recon, tactical_signal_hold|regroup|quiet), booster/booster_<x>. Re-emits these shapes with small word lists.
    Also: ship/menu/shared/victory_pose/victorypose_<x> (victory-pose table, 18), shared/assignment/{major_order_icon,
    campaign_icon_<x>} (galactic-presence hologram markers), shared/terminal/<x>, shared/objective/objective_{bot,il,
    gen,bug}_<x> (objective entity table next to content/objectives/... names).
    And: ship/menu/dss/{icon_dss_<action>,dss_preview_<action>,icon_vote,dss_hologram_look} (action = galactic
    presence tactical_action_<x>), shared/hud/misc/<x>, emote phrases (emote_fire_in_the_hole, _spartan_kick,
    _push_ups, _hitchhiker: slang, not loc words)."""
    dirs = ['_udlr', '_lr', '_ud', '_r', '_l', '_u', '_d', '_click', '']
    axes = ('left_stick', 'right_stick', 'mouse_movement', 'mouse_wheel', 'mouse_scroll', 'touchpad', 'gyro',
            'dpad', 'left_trigger', 'right_trigger')
    E.product(['content/ui/shared/input/axis_' + a for a in axes], dirs)
    W = set()
    for n in lower_names(n64):
        if n.startswith(('content/ui/ship/menu/shared/emote/', 'content/ui/ship/menu/shared/booster/',
                         'content/ui/mission/hud/wheel/', 'content/ui/ship/menu/shared/victory_pose/',
                         'content/ui/shared/assignment/', 'content/ui/ship/menu/dss/')):
            W.update(n.rsplit('/', 1)[1].split('_')[1:])
    W = sorted(w for w in W if w)
    fams = [f + p for f, p in (('content/ui/ship/menu/shared/emote/', 'emote_'),
                               ('content/ui/ship/menu/shared/booster/', 'booster_'),
                               ('content/ui/mission/hud/wheel/comms/', 'comms_'),
                               ('content/ui/ship/menu/shared/victory_pose/', 'victorypose_'),
                               ('content/ui/shared/assignment/', 'campaign_icon_'),
                               ('content/ui/ship/menu/dss/', 'icon_dss_'), ('content/ui/ship/menu/dss/', 'dss_preview_'))]
    E.product(fams, W)
    E.product(fams, [a + '_' for a in W], W)


def gen(E=None):
    """Every rule's candidates into E (an Emit; default: text lines on stdout)."""
    own = E is None
    if own:
        E = Emit()
    n64, _ = load_known()
    gen_dlltab(E, n64)
    R = records()
    kw = key_words()
    W = ui_words(n64, R)
    gen_strat(E, n64, R, kw)
    gen_strat_perm(E, n64, R)
    gen_item(E, n64, R)
    gen_weapon(E, n64, R, W)
    gen_ship(E, n64, R, kw)
    gen_xaml(E, n64)
    gen_loc(E, n64, kw)
    gen_passive(E, n64, R)
    gen_ammo(E, n64, R, W)
    gen_iconref(E, n64)
    if own:
        E.close()


def gen_batch(path):
    """The same candidates as `gen`, written as products for `namehash batch` (tools/namehash/product.go)."""
    E = Emit(path)
    gen(E)
    E.close()


def big():
    n64, _ = load_known()
    os.makedirs(PARTS, exist_ok=True)
    words = []
    tok = os.path.join(CONTEXT, 'textures', 'tokens.txt')   # rebuilt by textures.py every run
    for line in open(tok, encoding='utf-8', errors='replace'):
        w = line.strip()
        if re.fullmatch(r'[a-z0-9]{1,24}', w):
            words.append(w)
        if len(words) >= 20000:
            break

    def wr(name, lines):
        p = os.path.join(PARTS, name)
        open(p, 'w').write('\n'.join(x if x else '<empty>' for x in lines) + '\n')
        return p
    a = wr('ui_strat_pre.txt', strat_prefixes(n64))
    b = wr('ui_w20k.txt', words)
    c = wr('ui_w20k_both.txt', [''] + words + ['_' + w for w in words])
    d = wr('ui_weapon_pre.txt', [WEAPON_DIR + 'weapon_' + x + '_' for x in WEAPON_CATS[:8]])
    e = wr('ui_icon_hud.txt', ['_icon_hud'])
    nh, tg = paths.NAMEHASH, paths.TARGETS
    q = lambda *xs: ' '.join('"%s"' % x for x in xs)  # noqa: E731
    print(q(nh) + ' product ' + q(tg, os.path.join(PARTS, 'ui_strat2.tsv')) + ' 8 ' + q(a, b, c))
    print(q(nh) + ' product ' + q(tg, os.path.join(PARTS, 'ui_weapon2.tsv')) + ' 8 ' + q(d, b, c, e))


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'gen'
    if cmd == 'gen-batch' and len(sys.argv) > 2:
        gen_batch(sys.argv[2])
    elif cmd in ('extract', 'gen', 'big'):
        {'extract': extract, 'gen': gen, 'big': big}[cmd]()
    else:
        sys.exit(__doc__)
