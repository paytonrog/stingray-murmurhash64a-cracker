#!/usr/bin/env python3
"""Name rules from static analysis of the game binaries (game.dll images).

These rules run only when config.local.json names a game.dll image ("decrypted_dll"); without one every command here
skips with a note.

  python binary.py extract [--all]  # scan the game.dll image -> work/hd2/context/binary/ (current build;
                                    #   --all also older builds' images, read-only: their strings add to the
                                    #   word lists. List them in config.local.json under "hd2" as
                                    #   "extra_images": ["<older game.dll image>", "<folder>/build-*/game.dll"]
                                    #   (paths or globs); without that key --all scans the current image only)
  python binary.py gen              # candidates on stdout (current known names read fresh) -> | hashprobe
  python binary.py gen-batch <file> # the same candidates as products for `namehash batch` (used by gpuloop)

Gameplay is C++ in game.dll; names built at runtime come from its code. Findings on build 26568081:

  * printf templates: 218 space-free format strings, ~45 name-like (planet_reveal_%u, arc%d_beat%d, panel_%d,
    %s_v%02d, mission_badge_operation_default_cr%d_mission%d ...). Filled with numbers / vocabulary, under every known
    folder: 0 resource hits. Older builds add only mission_badge_operation_%s_cr%d_mission%d and panel_%d_mine_%d.
    Not in gen (no yield).
  * Resource names are mostly referenced as compile-time 64-bit hashes: 3,500 immediates + 10,500 .rdata/.data
    qwords are unresolved targets (context/binary/hash_constants.tsv). Tables found: video table (bk2, package, id
    where id = thin(first token)<<32 | thin(video id)), objective package enum table, projector package tables
    (41 biome terrain projectors + 41 minimap projectors), hardcoded UI material / texture lists.

Rules:
  VIDEO   content/videos/ship/<id> and packages/generated/videos/video_<id>. The ship video table's ids are thin
          hashes of strings like ad_fl_armor_a, news_szl_s1_botattack_a, propagandacallout_superearth_a; older
          builds (2024) hold the id strings as literals (ad_adm_arc1_beat1_story_mission_start_a, news_fl_arc2_beat2_
          gloom_appear_a ...). Ids = every (ad|news|misc|dss|propagandacallout)_* string of every scanned image, plus
          arc/beat (0-9 x 0-12) and _a.._f variant expansions, plus propagandacallout_<faction>_<a..zz>.
          First run: 65 videos + 65 packages (130 names), ~65k candidates. Folders: content/videos/{ship,
          ship_small,title,splash,tutorial}/ + every known lower-case video folder; the known leaves of those
          folders join the ids (with the folder word added / removed: tutorial_idle_flag <-> idle_flag). ~130k.
  FONT    font family names of the Noesis URIs (/testament;component/font/#<Family>) -> snake-case variants x style
          (_bold, _regular ...) x language suffix under content/fonts/ and content/ui/font/: 3 hits
          (nimbus_sans_bold, content/fonts/nimbus_sans_bold_ru), ~0.3M candidates. Skipped while every font
          resource of the build is named (checked against the snapshot each run; comes back on a new build).
  MISSION packages/content/<cy|il|bug|gen|se>_<w1>[_<w2>[_<w3>]] (words and number+unit tokens (2h, 10mps) of
          known objective / package names, w3 from
          the top 150): 1 hit (cy_world_orbital_cannon) at 4.2G in product mode; gen keeps the two-word part (~4M).
  PROJECTOR content/env_shared/assets/terrain_projectors/<biome>[_<variation>]_planet_<generic|specific>_projector
          and packages/content/[minimap_]<same leaf>. game.dll has a switch unit hash -> projector package;
          the data library's planet data gives each planet setup a generic + specific projector unit. Seed
          master_projector; 104 names (units + packages + minimap packages).
  SCATTER packages/generated/scatter_settings/<biome>[_<variation>]/<kind> (default, se_city, ...), from the
          scatter package switch in game.dll: 25 names.
  SIBLING every cluster of hash constants (context/binary/hash_constants.tsv: data tables, code switches) that holds
          unresolved targets and known names -> one-token substitution / insertion / append of the known leaves with
          the 1,000 most common known-name tokens (all-digit tokens included), in the known folders. 4 hits at 3,000
          tokens (env_snowy_forest_shared, cy_factory_world_orbital_cannon, cha_conscript_ivory_legion_commander).
          Second pass for content/ui clusters with the 25k English localization words (context/ui/loc_words.txt):
          3 hits (booster_flexible_body_budget, emote_raider_cheer, player_vision_cone). Open / known taken from
          the live index; every known leaf of a cluster is used: ~450M + ~225M candidates.
  LOCGROUP packages/generated/location_groups/<p><word>[/<faction>] (see gen_archive), ~0.3M.
  ARCHIVE archive id = hash(package name). Unnamed archives -> their named members' leaves in the package families
          (learned on 1,951 named archives: stamps = level leaf (+ /bugs|/cyborg|/illuminate), loadout/enemies = unit
          leaf, content = obj_ wwise bank minus obj_ or unit leaf, videos = bk2 leaf). 49 stamp packages; objective
          banks obj_cy_<mission> -> packages/content/cy_factory_world_<mission>: 11.
"""
import os as _os, sys as _sys  # noqa: E401
_d = _os.path.dirname(_os.path.abspath(__file__))
while not _os.path.isfile(_os.path.join(_d, 'loop', 'paths.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'loop'))
import paths  # noqa: E402
import os
import re
import string
import struct
import sys
import glob
import collections

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import ROOT, WORK, CONTEXT, load_known, Emit  # noqa: E402

# ---- one place for build-specific inputs ----
# These rules run only when config.local.json names a game.dll image ("decrypted_dll", a memory-mapped image at
# IMAGE_BASE); otherwise every command here skips with a note.
# The end of the code section in hash_constants() (text_end) is that of build 26568081.
BUILD_IMAGE = os.environ.get('HD2_GAMEDLL_IMAGE', paths.DECRYPTED_DLL or '')
# older builds' images for `extract --all`: config.local.json "hd2": {"extra_images": ["<path or glob>", ...]}
EXTRA_IMAGES = paths.LOCAL.get('extra_images') or []
if isinstance(EXTRA_IMAGES, str):
    EXTRA_IMAGES = [EXTRA_IMAGES]
IMAGE_BASE = 0x180000000
CTX = os.path.join(CONTEXT, 'binary')
SNAPSHOT = os.environ.get('STINGRAY_SNAPSHOT', paths.SNAPSHOT)
WL = os.path.join(CTX, 'word_lists')

VIDEO_ID_RE = re.compile(rb'(?:ad|news|misc|dss|propagandacallout)_[A-Za-z0-9_]+')
FONT_RE = re.compile(rb';component/font/(?:fallback/)?#([^\x00]+)\x00')
FMT_RE = re.compile(r'%(0?\d*)(?:ll|l|I64|z)?([sduixX])')
FACTIONS = ['superearth', 'bugs', 'bug', 'terminid', 'terminids', 'cyborg', 'cyborgs', 'automaton', 'automatons',
            'illuminate', 'squid', 'squids', 'generic', 'general', 'ministry']
FONT_STYLES = ['', '_regular', '_bold', '_black', '_medium', '_light', '_italic', '_bold_italic', '_heavy',
               '_semibold', '_condensed', '_extended', '_ext', '_ext_bold']
FONT_LANGS = ['', '_ko', '_jp', '_cn', '_tc', '_sc', '_ru', '_th', '_ar', '_latin', '_pl', '_hk', '_prc']
FONT_DIRS = ['content/fonts/', 'content/ui/font/', 'content/ui/font/fallback/']
MISSION_PRE = ['cy_', 'il_', 'bug_', 'gen_', 'se_']


def image_strings(img):
    for m in re.finditer(rb'[\x20-\x7e\t]{3,}\x00', img):
        yield m.start(), m.group()[:-1].decode()


def namelike_template(s):
    if not re.fullmatch(r'[A-Za-z0-9_/%.\-]+', s) or not FMT_RE.search(s):
        return False
    lit = FMT_RE.sub('', s)
    return bool(re.search(r'[A-Za-z]', lit)) and not lit.startswith('/')


def pointer_tables(img, strs, minrun=3):
    """Runs of 8-byte aligned VAs pointing at NUL-terminated strings."""
    n = len(img) // 8
    arr = struct.unpack_from('<%dQ' % n, img, 0)
    tables, cur = [], []
    for i, v in enumerate(arr):
        r = v - IMAGE_BASE
        if 0 <= r < len(img) and r in strs:
            if cur and i != cur[-1][0] + 1:
                if len(cur) >= minrun:
                    tables.append(cur)
                cur = []
            cur.append((i, strs[r]))
        else:
            if len(cur) >= minrun:
                tables.append(cur)
            cur = []
    return tables


def hash_constants(img, targets, known):
    """mov r64, imm64 in code and aligned qwords in data that are unresolved targets / known names."""
    out = []
    text_end = min(len(img), 0x1f99000)
    for m in re.finditer(rb'[\x48\x49][\xb8-\xbf]', img[0x1000:text_end]):
        a = 0x1000 + m.start()
        v = struct.unpack_from('<Q', img, a + 2)[0]
        if v in targets:
            out.append(('imm_open', a, v, targets[v]))
        elif v in known:
            out.append(('imm_known', a, v, known[v]))
    for a in range(text_end, len(img) - 8, 8):
        v = struct.unpack_from('<Q', img, a)[0]
        if v in targets:
            out.append(('data_open', a, v, targets[v]))
        elif v in known:
            out.append(('data_known', a, v, known[v]))
    return out


def extract(all_builds):
    os.makedirs(WL, exist_ok=True)
    images = [BUILD_IMAGE]
    if all_builds:
        extra = sorted({os.path.abspath(p) for g in EXTRA_IMAGES for p in glob.glob(g)} - {os.path.abspath(BUILD_IMAGE)})
        if not extra:
            print('extract --all: no extra images (config.local.json "hd2": {"extra_images": [...]} lists none, or '
                  'none of its paths exist); scanning the current image only', file=sys.stderr)
        images += extra
    n64, _ = load_known()
    known = {int(h, 16): n for h, n in n64.items()}
    targets = {}
    tfile = paths.TARGETS
    for l in open(tfile):
        p = l.rstrip('\r\n').split('\t')
        if len(p) > 2 and p[1] == '64' and p[2] not in n64:
            targets[int(p[2], 16)] = p[0]
    video_ids, fonts, templates, words = set(), set(), collections.defaultdict(set), set()
    for k, path in enumerate(images):
        img = open(path, 'rb').read()   # read-only
        # the build label: a 'build-<n>' folder in the image's path, else the file name (an image of your own)
        build = next((x for x in re.split(r'[\\/]', path) if x.startswith('build-')), os.path.basename(path))
        strs = dict(image_strings(img))
        if k == 0:
            with open(os.path.join(CTX, 'game_strings.tsv'), 'w', encoding='utf-8') as f:
                for a, s in strs.items():
                    f.write('%x\t%s\n' % (a, s.replace('\t', '\\t')))
            with open(os.path.join(CTX, 'hash_constants.tsv'), 'w') as f:
                for r in hash_constants(img, targets, known):
                    f.write('%s\t%x\t%016x\t%s\n' % r)
        for s in strs.values():
            if '%' in s and namelike_template(s):
                templates[s].add(build)
        for t in pointer_tables(img, strs):
            words.update(s for _, s in t)
        video_ids.update(m.group().decode() for m in VIDEO_ID_RE.finditer(img))
        fonts.update(m.group(1).decode('ascii', 'replace') for m in FONT_RE.finditer(img))
        print('%s: %d templates, %d table words, %d video ids' % (build, len(templates), len(words),
                                                                 len(video_ids)), file=sys.stderr)
    with open(os.path.join(CTX, 'templates.tsv'), 'w', encoding='utf-8') as f:
        for s, bs in sorted(templates.items()):
            f.write('%s\t%d\t%s\n' % (s, len(bs), min(bs)))
    for name, data in (('table_words.txt', words), ('video_id_strings.txt', video_ids), ('font_families.txt', fonts)):
        data = set(data) | set(x for x in read_list(name) if x)   # keep what older (--all) scans found
        with open(os.path.join(WL, name), 'w', encoding='utf-8') as f:
            f.write('\n'.join(sorted(data)) + '\n')


def read_list(name):
    p = os.path.join(WL, name)
    return [l.rstrip('\n') for l in open(p, encoding='utf-8')] if os.path.exists(p) else []


VIDEO_DIRS = ['ship', 'ship_small', 'title', 'splash', 'tutorial']   # content/videos/<dir>/ (plus learned ones)


def video_dirs(n64):
    """content/videos/<d>/ folders for the video ids: the fixed list plus every known content/videos folder whose
    known leaves are all lower case (stratagems/ holds Mixed_Case display names, not video ids)."""
    fold = collections.defaultdict(list)
    for n in n64.values():
        if n.startswith('content/videos/') and n.count('/') == 3:
            d, b = n.rsplit('/', 1)
            fold[d].append(b)
    ds = {'content/videos/%s/' % d for d in VIDEO_DIRS}
    ds |= {d + '/' for d, bs in fold.items() if all(b == b.lower() for b in bs)}
    return sorted(ds)


def gen_video(E, n64=None):
    ids = set(read_list('video_id_strings.txt'))
    tmpl = {re.sub(r'arc\d+_beat\d+', 'ARC', i) for i in ids if re.search(r'arc\d+_beat\d+', i)}
    let = list(string.ascii_lowercase)
    for t in tmpl:
        for a in range(10):
            for b in range(13):
                x = t.replace('ARC', 'arc%d_beat%d' % (a, b))
                ids.add(x)
                base = x[:-2] if re.search(r'_[a-z]$', x) else x
                ids.update(base + '_' + s for s in let[:6])
    suf = let + [a + b for a in let for b in let]
    for fac in FACTIONS:
        ids.update('propagandacallout_%s_%s' % (fac, s) for s in suf)
    dirs = video_dirs(n64 or {}) + ['packages/generated/videos/video_']
    # the known leaves of every lower-case video folder go to every video folder (ship_small/idle_flag next to
    # tutorial/tutorial_idle_flag), with the folder word added / removed as a leading token
    for n in (n64 or {}).values():
        if n.startswith('content/videos/') and n.count('/') == 3 and n == n.lower():
            b = n.rsplit('/', 1)[1]
            ids.add(b)
            for d in VIDEO_DIRS + ['video', 'videos', 'cs', 'cutscene']:
                ids.add(d + '_' + b)
                if b.startswith(d + '_'):
                    ids.add(b[len(d) + 1:])
    E.product(dirs, sorted(ids))


def gen_font(E):
    fams = read_list('font_families.txt') + ['Nimbus Sans', 'Noto Sans CJK', 'Monaco']
    names = set()
    for f in fams:
        toks = [t for t in re.split(r'[\s\-]+', f) if t]
        for i in range(len(toks)):
            for j in range(i + 1, len(toks) + 1):
                s = toks[i:j]
                for sep in ('_', ''):
                    n = sep.join(s)
                    names.update((n, n.lower()))
                names.add('_'.join(re.sub(r'(?<=[a-z])(?=[A-Z])', '_', t) for t in s).lower())
    E.product([d + n for d in FONT_DIRS for n in sorted(names)], FONT_STYLES, FONT_LANGS)


def gen_mission(E, n64):
    c = collections.Counter()
    for n in n64.values():
        if n.startswith(('content/objectives', 'packages/content')) or 'mission' in n:
            for t in re.split(r'[/_.]+', n):
                # words and number+unit tokens (10mps, 4ga, 6km); plain numbers stay out
                if len(t) > 1 and re.fullmatch(r'[a-z]+|[0-9]+[a-z]+', t):
                    c[t] += 1
    ws = [w for w, _ in c.most_common(1000)]
    E.product(['packages/content/' + p for p in MISSION_PRE], ws)
    E.product(['packages/content/%s%s_' % (p, a) for p in MISSION_PRE for a in ws], ws)


SCATTER_KINDS = ['default', 'se_city', 'cave', 'meadow', 'mountain', 'lush', 'v2', 'city', 'bugs', 'scorch', 'cyborg',
                 'illuminate', 'gloom', 'spore', 'hive', 'infested', 'urban']


def planet_biomes(n64):
    """Biome / variation names: token runs of planet setups, scatter-setting folders and terrain projector names."""
    runs = set()
    for n in n64.values():
        m = (re.match(r'content/level_generation_settings/planet_settings/planet_setup/planet_([a-z0-9_]+)$', n) or
             re.match(r'packages/generated/scatter_settings/([a-z0-9_]+)/', n) or
             re.match(r'content/env_shared/assets/terrain_projectors/(?:minimap_)?([a-z0-9_]+?)_planet_', n) or
             re.match(r'content/planet_([a-z_]+)/assets/variation_([a-z0-9_]+)/', n))
        if not m:
            continue
        for g in m.groups():
            t = g.split('_')
            for i in range(len(t)):
                for j in range(i + 1, min(len(t), i + 3) + 1):
                    runs.add('_'.join(t[i:j]))
        if len(m.groups()) == 2:   # planet + variation -> <last planet word>_<variation>
            runs.add(m.group(1).split('_')[-1] + '_' + m.group(2))
    return sorted(runs)


def gen_planet(E, n64):
    """PROJECTOR + SCATTER: per-biome names (seeded from the projector switch / scatter code in game.dll)."""
    bs = planet_biomes(n64)
    kinds = set(SCATTER_KINDS)
    for n in n64.values():
        m = re.match(r'packages/generated/scatter_settings/[a-z0-9_]+/([a-z0-9_]+)$', n)
        if m:
            kinds.add(m.group(1))
    kinds = sorted(kinds)
    for a in bs:
        bl = [a] + [a + '_' + x for x in bs if x != a]
        E.product([pre + b for pre in ('content/env_shared/assets/terrain_projectors/', 'packages/content/',
                                       'packages/content/minimap_') for b in bl],
                  ['_planet_generic_projector', '_planet_specific_projector'])
        E.product(['packages/generated/scatter_settings/%s/' % b for b in bl], kinds)


SIBLING_MAX_LEAVES = 2000   # per cluster; the largest cluster holds ~800 known leaves, so this only guards size


def gen_siblings(E, n64, nvoc=1000, voc=None, dir_prefix=''):
    """SIBLING: clusters of hash constants (data tables, code switches) that hold unresolved targets and known names:
    one-token substitutions / insertions / appends of the known leaves, in the known folders.
    Open / known is decided from the live index (n64), not from the flags hash_constants.tsv was written with: a
    constant that was open at extract time and is named now counts as a known sibling."""
    path = os.path.join(CTX, 'hash_constants.tsv')
    if not os.path.exists(path):
        return
    c = collections.Counter()
    for n in n64.values():
        for t in re.split(r'[/_.]+', n):
            if re.fullmatch(r'[a-z0-9]+', t):   # all-digit tokens too: foo_01 -> foo_02
                c[t] += 1
    if voc is None:
        voc = [w for w, _ in c.most_common(nvoc)]
    rows = []
    for l in open(path):
        k, a, v, n = l.rstrip('\n').split('\t')
        rows.append((k.split('_')[0], int(a, 16), v, v not in n64))
    # Every candidate is <cluster folder>/<head><word><tail>, where head/tail are what is left and right of the edited
    # token position of a known leaf. Written per cluster as folders x (set of edited leaves) this is a 2.5 GB batch
    # file (a cluster has one to a few folders, so nearly every candidate is spelled out) and 36 s of set building.
    # So the (folder/head, tail) pairs of all clusters are collected and emitted as one product per distinct tail:
    # prefixes x words x [tail]. Duplicates: a leaf edit that two positions both produce is emitted twice, the same
    # pair coming from two clusters once.
    by_tail = collections.defaultdict(set)
    seen = set()
    for kind, gap in (('data', 0x100), ('imm', 0x800)):
        rs = sorted(r for r in rows if r[0] == kind)
        cl, cur = [], []
        for r in rs:
            if cur and r[1] - cur[-1][1] > gap:
                cl.append(cur)
                cur = []
            cur.append(r)
        cl.append(cur)
        for cc in cl:
            kn = sorted(set(n64[r[2]] for r in cc if not r[3] and r[2] in n64))
            if not kn or not any(r[3] for r in cc) or tuple(kn) in seen:
                continue
            seen.add(tuple(kn))
            dirs, edits = set(), set()
            for n in kn[:SIBLING_MAX_LEAVES]:
                if '/' not in n:
                    continue
                d, b = n.rsplit('/', 1)
                if not d.startswith(dir_prefix):
                    continue
                dirs.add(d)
                t = b.split('_')
                for i in range(len(t)):
                    head = ''.join(x + '_' for x in t[:i])
                    edits.add((head, ''.join('_' + x for x in t[i + 1:])))  # token i replaced by a word
                    edits.add((head, ''.join('_' + x for x in t[i:])))      # a word inserted before token i
                edits.add((b + '_', ''))                                     # a word appended
            for d in dirs:  # every edited leaf of the cluster goes to every folder of the cluster
                for head, tail in edits:
                    by_tail[tail].add(d + '/' + head)
    # tails that share the same prefix set go into one product (the word list is written once per product: with
    # every known leaf of a cluster in use, one product per tail would write the 25k loc words 1,153 times, 460 MB)
    groups = collections.defaultdict(list)
    for tail, pre in by_tail.items():
        groups[frozenset(pre)].append(tail)
    for pre, tails in sorted(groups.items(), key=lambda x: sorted(x[1])):
        E.product(sorted(pre), voc, sorted(tails))


ARC_TYPES = ['package', 'level', 'unit', 'material', 'texture', 'animation', 'particles', 'physics', 'prefab', 'entity',
             'speedtree', 'state_machine', 'bones', 'wwise_bank', 'wwise_dep', 'bk2', 'ragdoll_profile']
PKG_FAMS = ['packages/content/', 'packages/generated/stamps/', 'packages/generated/loadout/', 'packages/generated/enemies/',
            'packages/generated/videos/', 'packages/generated/videos/video_', 'packages/planets/', 'packages/generated/',
            'packages/', 'packages/content/minimap_']
STAMP_FACTIONS = ['/bugs', '/cyborg', '/illuminate', '/illumin']   # /illumin: truncated, as in regions/*/illumin
OBJ_MIDS = ['', 'world_', 'factory_world_', 'city_', 'city_world_', 'hive_world_', 'colony_', 'factory_', 'horde_']
LG = 'packages/generated/location_groups/'
LG_FACTIONS = ['', '/bugs', '/cyborg', '/illuminate', '/illumin', '/arctic', '/desert', '/forest']

_SNAP = None


def snapshot():
    """The build's resources.tsv.gz read once: ({archive: set(member hashes)} for ARC_TYPES members,
    set of font resource hashes). None without a snapshot."""
    global _SNAP
    if _SNAP is None:
        path = os.path.join(SNAPSHOT, 'resources.tsv.gz')
        if not os.path.exists(path):
            return None
        import gzip
        from common import murmur64
        tn = {'%016x' % murmur64(t): t for t in ARC_TYPES}
        font = '%016x' % murmur64('font')
        arcs, fonts = collections.defaultdict(set), set()
        for l in gzip.open(path, 'rt'):
            p = l.rstrip('\n').split('\t')
            if p[0] == font:
                fonts.add(p[1])
            if p[0] == 'type' or p[0] not in tn:
                continue
            for a in p[8].split(','):
                arcs[a].add(p[1])
        _SNAP = (arcs, fonts)
    return _SNAP


def fonts_all_named(n64):
    """True when every font resource of the build is named (then FONT cannot hit; it comes back on a new build)."""
    s = snapshot()
    return bool(s and s[1]) and all(h in n64 for h in s[1])


def lg_vocab(n64):
    """Tokens of the known location_groups leaves (missions, satellites, extraction, zone, outpost, se, ...)."""
    w = set()
    for n in n64.values():
        if n.startswith(LG):
            w.update(t for t in n[len(LG):].split('/')[0].split('_') if re.fullmatch(r'[a-z]+', t))
    return w


def gen_archive(E, n64):
    """ARCHIVE: an archive id is the hash of its package name. For every unnamed archive, its named members' leaves
    (and parent folder, obj_/cha_/wep_ stripped) in the package families; stamps also /<faction>; objective wwise
    banks obj_<faction>_<mission> -> packages/content/<faction>_<mid><mission> (mid: world_, factory_world_ ...).
    LOCGROUP (two-word location_groups form, for the unnamed city-stamp archives: members under content/env_shared/
    stamps/world/city, city_bug, city_cyborg ...): packages/generated/location_groups/<p><b>[/<faction>], b from the
    word tokens of the unnamed archives' stamp members (leaves and folders) plus the tokens of the known
    location_groups leaves (missions_cyborg_base, satellites_se_habitat, outpost_bug_easy ...), p = '' | <word>_ |
    the 1-2 leading tokens of a known location_groups leaf (missions_se_, outpost_bug_ ...). One product, ~1M."""
    s = snapshot()
    if not s:
        return
    arcs = s[0]
    lgv = lg_vocab(n64)
    every = set()   # the leaves of every unnamed archive (one product for all archives; 80% repeat between them)
    allst = set()   # word tokens of the stamp members of the unnamed archives
    for a, mem in arcs.items():
        if a in n64:
            continue
        leaves, stw = set(), set()
        for h in sorted(mem):   # a set: sorted, so the E.line order below does not depend on the hash seed
            m = n64.get(h)
            if not m or '/' not in m or m.startswith('core/'):
                continue
            d, lf = m.rsplit('/', 1)
            if lf.isdigit():
                continue
            leaves.update((lf, d.rsplit('/', 1)[-1]))
            if '/stamps/' in m:
                for x in (lf, d.rsplit('/', 1)[-1]):
                    stw.update(t for t in x.split('_') if re.fullmatch(r'[a-z]+', t) and len(t) > 1)
            for pre in ('obj_', 'cha_', 'wep_', 'haz_', 'vehicle_', 'stratagems_', 'm_'):
                if lf.startswith(pre):
                    leaves.add(lf[len(pre):])
            if lf.startswith('obj_') and lf.count('_') >= 2:
                fac, rest = lf[4:].split('_', 1)
                for mid in OBJ_MIDS:
                    E.line('packages/content/%s_%s%s' % (fac, mid, rest))
        every.update(leaves)
        allst |= stw
    # LOCGROUP: one product for all unnamed archives (the archive is only known to be some location group)
    w = sorted(allst | lgv)
    pre = {''} | {x + '_' for x in w}
    for n in n64.values():
        if n.startswith(LG):
            t = n[len(LG):].split('/')[0].split('_')
            for i in range(1, min(2, len(t) - 1) + 1):
                pre.add(''.join(x + '_' for x in t[:i]))
    E.product([LG + p for p in sorted(pre)], w, LG_FACTIONS)
    every = sorted(every)
    E.product(PKG_FAMS, every)
    E.product(['packages/generated/stamps/' + lf for lf in every], STAMP_FACTIONS)


def gen(E=None):
    """Every rule's candidates into E (an Emit; default: text lines on stdout)."""
    own = E is None
    if own:
        E = Emit()
    n64, _ = load_known()
    gen_video(E, n64)
    if not fonts_all_named(n64):   # FONT: skipped while every font resource of the build is named
        gen_font(E)
    gen_mission(E, n64)
    gen_planet(E, n64)
    gen_archive(E, n64)
    gen_siblings(E, n64)
    loc = os.path.join(CONTEXT, 'ui', 'loc_words.txt')   # English localization words (ui module)
    if os.path.exists(loc):
        words = [l.strip() for l in open(loc, encoding='utf-8') if l.strip()]
        gen_siblings(E, n64, voc=words, dir_prefix='content/ui')
    if own:
        E.close()


def gen_batch(path):
    """The same candidates as `gen`, written as products for `namehash batch` (tools/namehash/product.go)."""
    E = Emit(path)
    gen(E)
    E.close()


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'gen'
    if cmd == 'extract':
        if paths.need(BUILD_IMAGE, 'binary rules (game.dll strings and tables)'):
            extract('--all' in sys.argv)
    elif cmd in ('gen', 'gen-batch') and (cmd == 'gen' or len(sys.argv) > 2):
        # gen and gen-batch read what extract wrote; without a game.dll image there is nothing to read, and both
        # skip the same way (the same candidates in both modes: none)
        if paths.need(os.path.join(CTX, 'hash_constants.tsv') if os.path.isdir(CTX) else '',
                      'binary rules (run `binary.py extract` with a game.dll image first)'):
            gen() if cmd == 'gen' else gen_batch(sys.argv[2])
        elif cmd == 'gen-batch':
            open(sys.argv[2], 'w').close()   # an empty product file (no products), as gen prints no line
    else:
        sys.exit(__doc__)
