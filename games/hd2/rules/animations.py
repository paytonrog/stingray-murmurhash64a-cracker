#!/usr/bin/env python3
"""Name rules for `animation` resources (and the state machine state names that feed them).

    python animations.py extract   # state machines -> animations, from the build snapshot -> work/hd2/context/animations/
    python animations.py gen       # candidate full paths on stdout (pipe into hashprobe.exe targets.tsv), R1-R30 + S1/S2
    python animations.py gen-batch <out>  # the same as products for namehash/gpuprod -batch (what gpuloop runs)
    python animations.py gen-states  # only the S1/S2 "Layer/Name" candidates for state machine state hashes
    python animations.py big       # write part files for namehash.exe product mode and print the commands
    python animations.py stats     # what the rules would generate, per rule (counts only)

Build 26568081 has 10,855 animations (unnamed count: games/hd2/areas/animations.md). The loop
(gpuloop) runs `gen-batch` (R1-R30 and S1/S2) and `big` (B1-B9) every round; `gen-events` and `slots` are run by hand.
The "measured" counts and yields in the per-rule notes are from when each rule was added. gen-batch writes ~0.9 GB
(~25 s of CPU): R4, R7 and R27-R30 give their pieces as separate product parts (concat_blocks), not full names
(27.5 GB when they did); R1 (0.5 GB) is pairs x tokens, which no product of parts can hold without extra names.

Key input: every animation is referenced by a state machine (SM). The SM ties an animation to its unit: the folders of
the SM's named animations (or the SM's own resource name) give the folder, and the state names (resolved
"Layer/Name") give base names. Archives are useless for this (one archive holds 2,833 animations of many units).
extract parses all `state_machine` resources from the snapshot (filediver rawState layout: name u64, type u32,
anim count u32, anim offset u32, offsets relative to the state).

Measured when the rules were added, on build 26568081 with 3,337 animations named (historical; leave-one-out =
would the rule rebuild a named animation from the other names; yield = new names when the rules were first run, 622
in total):
  R1 one-token edit       substitute/insert/delete one '_' token of an SM's named base names (alphabet: SM tokens +
                          global top-300 tokens + numbers 0..20, digit-glued variants), in the SM's folders.
                          LOO 86.7%. Main engine of the bootstrap rounds (~300 of the 622).
  R2 state x affixes      state-name bases (tail, last two parts joined, full path joined, digit-stripped) x learned
                          suffixes/prefixes x the SM's wide folders (named folders + root x all named subfolders + words
                          of the SM's state paths). LOO 65.7% of named in resolved states. 91 names.
  R3 subfolder discovery  root x (single words from the SM's state names + ~90 folder words) x state bases x top
                          suffixes; finds folders no named animation shows (hitreacts/, stun/, face/). 84 names.
  R4 avatar weapons       cha_avatar/animation/weapons/<w>/<verb>[_<tag>][_<modifiers in any order>] over known weapon
                          folders + equipment folder names. LOO 97.6%. 22 names. Bases: its own constant AVW (not the
                          redefined AV) and the first-person fp_cha_avatar/animation/weapons/ (AVW_FP).
  R5 sibling verb sets    every named base name (+ _01.._05 variants) x every SM's wide folders (spawn_bughole_* in
                          charger -> impaler, scavenger, stalker). In the rounds.
  R6 sibling folders      base names of <p>/<a>/ under <p>/<b>/ for b in SM words + folder words
                          (upperbody/idle -> upperbody/aim_blocked). 12 names + their round expansion.
  R7 slot product         per SM, names with equal token count -> product of per-position token sets
                          (stagger_{light,medium}_{fwd,bwd,left,right}_{01..05}), applied to the SM's folders.
  R8 no-named SMs         SMs without any named animation: root guesses (unit folder, ancestors,
                          <ancestor>/animation/<unit>) x named subfolders x global vocabulary; female SMs also get
                          <name>_female / female_<name> (bridge_personnel generic_human). 33 names.
  R9 female transfer      in SMs whose name contains "female": every named animation name + "_female".
  S1 state names          (gen-states) SM layer prefixes x case variants of the state's own animations' base names
                          and of the SM's vocabulary; resolved states feed R2/R3. 3 new state names (the unresolved
                          states don't look like their animations). mine_strings targets include every SM state
                          (context/animations/sm_state_targets.tsv); S1/S2 are part of gen/gen-batch, so the loop
                          resolves the state of a newly named clip in the next round.
  R10 events as names     the SM's own event names (thin32, resolved; extract writes
                          context/animations/sm_events.json) + state tails, x numbers/phases (+ generic_ prefix, _female),
                          x the SM's folders and root x (subfolders, state words, events' first tokens). 50M. First run:
                          19 (generic_inspect_hologram_*, cha_stalker hit_reacts/death_normal_N, action_stab_* in warrior,
                          warrior_big, scavenger; airport platform_elevate/lower) and rebuilds the avatar seeds below.
  R11 bridge crew         generic_human/animation/generic/generic_<stem>_<N>_<phase>[_female], stems from all
                          bridge_personnel SMs' events/states/names (generic_attention_1_loop_female, generic_salute_1_enter).
                          1.2M. 12 names.
  S2 state names          (gen-states) events that transition INTO a state (34% of resolved states are named like one),
                          case variants, x the SM's layer prefixes. 5 new (Aim/Stand/Aim_High, Aim/Crouch/Aim_Hip, ...).
  R12 avatar upperbody    known upperbody/<w>/ folders x <stance>_<weapon class><suffix> grammar (upperbody/admin: 48).
  R13 nested siblings     <root>/<group>/<w>/ beside a named <root>/<group>/<x>/ (cha_seaf/animations/seaf/*). 87M.
  R14 locomotion grammar  <move><mod><dir><phase><num> in named .../locomotion folders (seaf/locomotion/stand: 54). 8M.
  R15 token pairs         <t1>[_<t2>]<suffix> from the SM's 80 most frequent tokens, in its named folders. 56M. 17 new
                          on first run (seaf frv/locomotion, generic_human, cha_boomer, cha_stalker, civilian stagger).
  big B4                  token triples with <group>/<token>/ folders per SM family (opened seaf/crouch, seaf/vehicles/frv,
                          seaf/hit_reacts, seaf/cover, generic_human cheer/robotics/admiral).
  gen-events              thin32 event-name candidates for hashprobe -thin (hits -> context/animations/events_extra.tsv).
  big B3                  cha_avatar/animation/{upperbody,weapons,}/<every dictionary token>/ x the upper-body grammar.
  A big search (cha_avatar/animation/<w1>/<w2>/<event name or state tail>[suffix], 33G) opened avatar folders
  upperbody/cape/ (layer "Base"/"Backpack" -> cape/base, cape/backpack_crouch), upperbody/aim_hip/ (layer 3 Aim/*:
  exit_left, switch_right, standing_<weapon class>) and weapons/generic/ (draw_primary, holster_sidearm[_prone]); R1/R6
  expand them each round.
gen writes ~313M lines (~4m40s, example timing). Big searches (`big`, namehash product): B1 two-token edits
per folder (14G) 13 new; B2 avatar <A>/<B>/ folders x names x weapon class (up to 189G) 15 new (upperbody/commend).
Bootstrap: the loop re-runs gen with the new names, so the rules expand each other until a round is empty.
  R16 cutscenes           the event of a cutscene SM state IS the file name; camera_unit, cutscene_destroyer,
                          cutscene_hellpod (SM e93e9835bce95d4a) and cutscene_shuttle (SM dfda431b0f4cc2c3) share events, so
                          stems x _altN x _NN x phases go to all four folders (cutscene_launch_alt3_02, ..._drop_alt1_04_loop).
  slots                   `python animations.py slots`: one-token edits with a GLOBAL vocabulary (top 6k dictionary tokens)
                          for files, state names (lower + Capitalized) and events (thin32), as pairs L + word + R,
                          written as `namehash batch` products for files and states (see slots()). The SM-local
                          alphabets of R1/S1 miss new tokens (bullpup, plasmagun,
                          pistol_angled, c4, detonator, stagger_massive_*); first runs: 97 files, 98 states.
  R17 un- antonyms        per SM, every named base name with one token swapped for its un-/de- antonym (docked <->
                          undocked, deploy <-> undeploy, activate <-> deactivate) in the SM's folders: drone backpacks'
                          backpack_idle_undocked (drone_mg, drone_generic_backpack, guard_dog_stun_backpack; state
                          Idle_Undocked / backpack_idle_undocked).
  thin events             product mode against 32-bit targets (gputhin -single): crack an SM's events with a big grammar
                          (noise ~ candidates x events / 2^32), then confirm through 64-bit file/state names.
                          Only merge confirmed thin names.
  R19 family grid         every named basename with each token swapped within its family (directions fwd/bck/lft/rgt,
                          left/right/back/front, l/r/f/b; sizes light/heavy/small/large; phases; stances; gaits; moods;
                          angles 45-180; speeds 0-30 mps; numbers 1-6) at once, capped at 4000 per name.
  R20 unnamed SMs         SMs with no resource name and no named clip (face SMs with Phonemes/* states, turrets with
                          yaw/pitch/fire): every animation root x {'', /face, /facial, /phonemes, /face/phonemes} x
                          the SM's state base names x a few numbers/directions/phases.
R21-R24, B8 and B9 are the shapes of 26 animation names from a vocabulary-free sibling solve (gpusolve):
  R21 tasks grammar       known task stems (task_scavenge, task_investigate, task_praying, guard_sentry) x _NN x
                          {'', enter, exit, idle, loop, loop_NN} + known tasks leaves, in <root>/tasks of every unit
                          with unnamed clips (named tasks folder or not). 0.4M.
  R22 direction grid      each direction run of a named clip (fwd, lft, fwd_lft, back_right ...) -> every direction
                          of its style incl. fused diagonals fwdlft/bckrgt/lftfwd and split ones (up to 3 runs at once).
                          Rebuilds the 6 jog_combat_6mps_fwd{lft,rgt}[_turn_*] of guy_staff from the others. 1.6M.
  R23 sibling units       every named clip's <sub path>/<leaf> (any depth, + phase swaps) under the root of every
                          unit with unnamed clips. 1.1M.
  R24 inflected swap      a token ending -ing/-ed swapped for the same inflection of an SM word (ranged_guarding_idle
                          + state Limp -> ranged_limping_idle; shiphub arrived_idle + depart -> departed_idle). 19M.
  big B8                  <unit>/animation[s]/tasks/{task_,}<words_alpha word>_<NN><phase>: the verb from nowhere
                          (rebuilds all 14 task_scavenge_01_* with every one held out). 5.9e9.
  big B9                  <folder>/<verb>_<word>_<word><number> (attack_car_flip_01). 2.5e11.
  gpusolve shapes that worked (filter the output by checking every token and the solved tail, then read each name):
    token job    <SM folder>/<t1>_[<t2>_][<t3>_]<solved <=8 bytes>, t = SM top-K tokens (K=100..300): 230 names
                 (add_hit_* grids, <gait>_walk_<n>mps, turns). slot job: <folder>/<name prefix>[<tok>_]<U>_<name
                 suffix> (middle-solve, U = any 1-8 bytes; recombines prefixes and suffixes of the SM's names): ~250.
    states: same shapes with capitals in -charset (BASE/Launch/launch_alt5_0N, vehicles/FRV/*, Leg_Dead_<L|R>_<F|B>).
    Chance names flood big runs (every target gets ~1 per 2^40 tries): only last-part vocab is checked by gpusolve,
    so check every token and the solved tail, and look at each name.
    gpusolve -ends cost grows faster than linearly with the number of endings: split ending lists into <= 150 lines.
Hand-written shapes as `big` product jobs (gpuprod; gpuloop re-runs only the new lines after a merge), see
hand_rule_parts():
  B5 prefix word + reordered state tokens  (add_taunts_minor_1, combat_additives3, action_target_aquired2)
  B6/B6b/B6m/B6n grid cell                 (a named clip's token-boundary prefix + one token + an ending, or a
                                           word before one of the SM's endings; the gpusolve tails are word lists)
  B7 unit token run + 1-2 words            (se_destroyer_weapons_extended_idle, tcs tower_light_rotate_start)
  R19 also swaps word+digit tokens (attack1 -> attack2) and angles 30/60, minor/major, small/big/large: the grid fill.
  Hold-out (the names of these shapes and the loop's later animation names removed from the index, rounds
  simulated): B5 shape 36/36, B6 shape 100/103, B7 shape 20/21 (without B5-B7: 2, 31, 0). First run 2.9e12
  candidates (the hold-out jobs ran at 190-500 GH/s: ~10-15 s of GPU); later rounds only the lines that are new (a dry
  round: none), and ~1 s of CPU to write the part files.
"""
import os as _os, sys as _sys  # noqa: E401
_d = _os.path.dirname(_os.path.abspath(__file__))
while not _os.path.isfile(_os.path.join(_d, 'loop', 'paths.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'loop'))
import paths  # noqa: E402
import collections
import gzip
import itertools
import json
import os
import re
import struct
import sys

SNAPSHOT = paths.SNAPSHOT  # resources.tsv.gz + content/<sha1>.gz
WORK = paths.WORK
CTX = os.path.join(WORK, 'context', 'animations')
NAMES = [paths.PUBLIC_NAMES, paths.CRACKED]
T_ANIM = '931e336d7646cc26'
T_SM = 'a486d4045106165c'
sys.path.insert(0, paths.LOOP)
from hashlookup import murmur64  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import most_common, ordered  # noqa: E402  (the output must not depend on the hash seed)


# ---------------------------------------------------------------- extract
def _offlist(b, o):
    n = struct.unpack_from('<I', b, o)[0]
    return list(struct.unpack_from('<%dI' % n, b, o + 4))


def parse_sm(b):
    goff = struct.unpack_from('<15I', b, 0)[2]
    layers = []
    if not goff:
        return layers
    for g in _offlist(b, goff):
        base = goff + g
        states = []
        for so in _offlist(b, base + 8):
            sb = base + so
            name, typ, ac, ao = struct.unpack_from('<QIII', b, sb)
            anims = ['%016x' % x for x in struct.unpack_from('<%dQ' % ac, b, sb + ao)] if ao and ac < 10000 else []
            states.append({'name': '%016x' % name, 'anims': anims})
        layers.append(states)
    return layers


def parse_sm_events(b):
    """(events of the SM, {state hash: [incoming event thin hashes]}): filediver rawState event map (event thin,
    link index) -> rawLink (target state index in the layer); header fields 3/4 = the SM's event list."""
    hdr = struct.unpack_from('<15I', b, 0)
    evs = ['%08x' % x for x in struct.unpack_from('<%dI' % hdr[3], b, hdr[4])] if hdr[4] and hdr[3] < 100000 else []
    inc = collections.defaultdict(set)
    if hdr[2]:
        for g in _offlist(b, hdr[2]):
            base = hdr[2] + g
            states = []
            for so in _offlist(b, base + 8):
                sb = base + so
                f = struct.unpack_from('<Q6I8x4I', b, sb)  # name, type, anims n/off, weights n/off, unk, (loop, add), events n/off, links n/off
                name, ec, eo, lc, lo = f[0], f[7], f[8], f[9], f[10]
                ev = struct.unpack_from('<%dI' % (2 * ec), b, sb + eo) if eo and ec < 10000 else ()
                links = [struct.unpack_from('<I', b, sb + lo + 16 * k)[0] for k in range(lc)] if lo and lc < 10000 else []
                states.append(('%016x' % name, [(ev[k], ev[k + 1]) for k in range(0, len(ev), 2)], links))
            for name, ev, links in states:
                for e, idx in ev:
                    idx = idx - (1 << 32) if idx >= 1 << 31 else idx
                    if 0 <= idx < len(links) and links[idx] < len(states):
                        inc[states[links[idx]][0]].add('%08x' % e)
    return evs, {k: sorted(v) for k, v in inc.items()}


def extract():
    os.makedirs(CTX, exist_ok=True)
    sms, anims, bad = [], {}, 0
    smev = {}
    for line in gzip.open(os.path.join(SNAPSHOT, 'resources.tsv.gz'), 'rt'):
        p = line.rstrip('\n').split('\t')
        if p[0] == T_ANIM:
            anims[p[1]] = p[8]
        if p[0] != T_SM:
            continue
        fn = os.path.join(SNAPSHOT, 'content', p[2][:2], p[2] + '.gz')
        try:
            raw = gzip.open(fn).read()
            sms.append({'sm': p[1], 'archives': p[8].split(','), 'layers': parse_sm(raw)})
            evs, inc = parse_sm_events(raw)
            smev[p[1]] = {'events': evs, 'inc': inc}
        except Exception as e:  # noqa: BLE001
            bad += 1
            print('bad state machine', p[1], e, file=sys.stderr)
    json.dump(sms, open(os.path.join(CTX, 'state_machines.json'), 'w'))
    json.dump(smev, open(os.path.join(CTX, 'sm_events.json'), 'w'))
    with open(os.path.join(CTX, 'animations.tsv'), 'w') as f:
        for h, a in sorted(anims.items()):
            f.write('%s\t%s\n' % (h, a))
    states = {s['name'] for o in sms for l in o['layers'] for s in l}
    with open(os.path.join(CTX, 'sm_state_targets.tsv'), 'w') as f:  # every SM state (targets.tsv only has the avatar's)
        for h in sorted(states):
            f.write('sm_state\t64\t%s\n' % h)
    nrefs = sum(len(s['anims']) for o in sms for l in o['layers'] for s in l)
    print('%d state machines (%d bad), %d states, %d animation refs, %d animations' % (len(sms), bad, len(states), nrefs, len(anims)))


# ---------------------------------------------------------------- context
def d(n): return n.rsplit('/', 1)[0]
def b(n): return n.rsplit('/', 1)[1]


ROOT = re.compile(r'^(.*?/animations?)(/.*)?$')
EXTRA = ['emotes', 'emotions', 'gestures', 'reactions', 'talk', 'talking', 'face', 'facial', 'head', 'fullbody', 'upperbody',
         'additive', 'additives', 'overrides', 'override', 'misc', 'generic', 'common', 'shared', 'movement', 'move',
         'turns', 'turn', 'deaths', 'death', 'hitreacts', 'hit_reacts', 'hit_react', 'hitreact', 'staggers', 'stagger',
         'stun', 'combat', 'passive', 'relaxed', 'alert', 'work', 'interactions', 'interaction', 'props', 'cutscene',
         'cutscenes', 'cinematics', 'bridge', 'ship', 'poses', 'pose', 'layers', 'aim', 'aiming', 'aim_blocked', 'cover',
         'crouch', 'prone', 'stand', 'standing', 'jump', 'jumps', 'land', 'landing', 'swim', 'swimming', 'vehicle',
         'vehicles', 'melee', 'attacks', 'attack', 'actions', 'action', 'idle', 'idles', 'locomotion', 'loco', 'spawn',
         'spawns', 'taunt', 'taunts', 'barks', 'bark', 'timer', 'mechanic', 'sprint', 'jog', 'walk', 'shield']


class Ctx:
    def __init__(self):
        self.D = {}
        for fn in NAMES:
            for line in open(fn, encoding='utf-8', errors='replace'):
                p = line.rstrip('\n').split('\t')
                if len(p) >= 3 and p[0] == 'murmur64':
                    self.D.setdefault(p[1], p[2])
        self.sms = json.load(open(os.path.join(CTX, 'state_machines.json')))
        self.anims = {}
        for line in open(os.path.join(CTX, 'animations.tsv')):
            h, a = line.rstrip('\n').split('\t')
            self.anims[h] = a
        self.nh = {h: self.D[h] for h in self.anims if h in self.D}
        self.unn = {h for h in self.anims if h not in self.D}
        self.named = set(self.nh.values())
        self.a2sm = collections.defaultdict(set)
        self.sm2a = collections.defaultdict(set)
        for i, o in enumerate(self.sms):
            for l in o['layers']:
                for s in l:
                    for a in s['anims']:
                        self.a2sm[a].add(i)
                        self.sm2a[i].add(a)
        self.tsm = sorted({i for h in self.unn for i in self.a2sm[h]})
        suf, pre = collections.Counter(), collections.Counter()
        for n in self.named:
            t = b(n).split('_')
            for k in range(1, len(t)):
                suf['_' + '_'.join(t[k:])] += 1
                pre['_'.join(t[:k]) + '_'] += 1
            m = re.match(r'^(.*?)(\d+)$', b(n))
            if m and not m.group(1).endswith('_'):
                suf[m.group(2)] += 1
        self.suf, self.pre = suf, pre
        self.subs = set()
        for n in self.named:
            m = re.match(r'.*?/animations?(/.*)?/[^/]*$', n)
            if m and m.group(1) and not m.group(1).startswith('/weapons'):
                self.subs.add(m.group(1))
        self.gsubs = {x for x in self.subs if x.count('/') == 1}
        self._words = {}

    def sm_name(self, i): return self.D.get(self.sms[i]['sm'])

    def sm_dirs(self, i):
        return {d(self.nh[a]) for a in self.sm2a[i] if a in self.nh}

    def sm_names(self, i):
        return {b(self.nh[a]) for a in self.sm2a[i] if a in self.nh}

    def expand(self, ds):
        out, roots, subs = set(ds), set(), set()
        for x in ds:
            m = ROOT.match(x)
            if m:
                roots.add(m.group(1))
                if m.group(2):
                    subs.add(m.group(2))
        for r in roots:
            out.add(r)
            out |= {r + s for s in subs}
        return out

    def unit_roots(self, i):
        sn, r = self.sm_name(i), set()
        if sn:
            u = d(sn)
            r |= {u + '/animation', u + '/animations', d(u) + '/animation', d(u) + '/animations'}
        return r

    def roots(self, i):
        ds = self.expand(self.sm_dirs(i))
        return {ROOT.match(x).group(1) for x in ds if ROOT.match(x)} or self.unit_roots(i)

    def state_names(self, i, only_unnamed=False):
        out = set()
        for l in self.sms[i]['layers']:
            for s in l:
                sn = self.D.get(s['name'])
                if sn and (not only_unnamed or any(a in self.unn for a in s['anims'])):
                    out.add(sn)
        return out

    def words(self, i):
        if i not in self._words:
            out = set()
            for sn in self.state_names(i):
                for p in sn.lower().split('/'):
                    out.add(p)
                    for t in p.split('_'):
                        if len(t) > 2 and not t.isdigit():
                            out |= {t, t + 's'}
            self._words[i] = out
        return self._words[i]

    def state_subs(self, i):
        out = set()
        for sn in self.state_names(i):
            ps = [p for p in sn.lower().split('/')[:-1] if p and p not in ('group_state', 'base_group', 'actions_group')]
            for p in ps:
                out |= {'/' + p, '/' + p.rstrip('s'), '/' + p + 's'}
            if len(ps) >= 2:
                out.add('/' + '/'.join(ps[-2:]))
        return out

    def wide_dirs(self, i):
        ds = self.expand(self.sm_dirs(i))
        for r in self.roots(i):
            ds.add(r)
            ds |= {r + s for s in self.gsubs | self.state_subs(i)}
        return ds


def bases(sn):
    parts = [p for p in sn.lower().split('/') if p]
    out = {parts[-1], '_'.join(parts)}
    if len(parts) > 1:
        out.add(parts[-2] + '_' + parts[-1])
    for x in list(out):
        m = re.match(r'^(.*?)_?\d+$', x)
        if m and m.group(1):
            out.add(m.group(1))
    return out


def numvars(V, hi=6):
    V = set(V)
    for x in list(V):
        m = re.match(r'^(.*?)_?(\d+)$', x)
        if m and m.group(1):
            V.add(m.group(1))
            for k in range(1, hi):
                V |= {'%s_%02d' % (m.group(1), k), '%s_%d' % (m.group(1), k)}
    return V


def _part(p):
    """A product part as a list: a str is one alternative, a set is sorted (seed-independent), a list keeps its order."""
    return [p] if isinstance(p, str) else list(ordered(p))


def exact_concat(heads, tails, tpre=None):
    """[(heads_i, tails_i)] whose products heads_i x tails_i give every string h + t of heads x tails exactly once:
    each string is kept at its split with the longest head. tails_i is None where it is all of `tails` (heads with no
    ambiguous split: nearly all of them); otherwise the sorted subset of tails kept for those heads. Deterministic.
    tpre: the set of non-empty prefixes of the tails, if the caller has it."""
    import bisect
    H, T = sorted(set(heads)), tails if isinstance(tails, (set, frozenset)) else set(tails)
    if tpre is None:
        tpre = {t[:k] for t in T for k in range(1, len(t) + 1)}
    full, part = [], {}
    for h in H:
        ext, j = [], bisect.bisect_right(H, h)  # the heads that extend h follow it in sorted order
        while j < len(H) and H[j].startswith(h):
            x = H[j][len(h):]
            if x in tpre:  # only an extension that begins some tail can split a string another way
                ext.append(x)
            j += 1
        keep = [t for t in T if not any(t.startswith(x) and t[len(x):] in T for x in ext)] if ext else None
        if keep is None or len(keep) == len(T):
            full.append(h)
        else:
            part.setdefault(tuple(sorted(keep)), []).append(h)
    out = [(full, None)] if full else []
    out += sorted(((hs, list(k)) for k, hs in part.items()), key=lambda x: x[0][0])
    return out


_TAILS = {}  # concat_blocks: tails set, product count, prefix set per tail shapes


def concat_blocks(ds, heads, *shapes):
    """Rule blocks (ds, heads_i, tail part, ...) for the names {h + t: h in heads, t a tail}, the tails being the
    union of `shapes` (each a tuple of parts whose product gives tails: one string from each part, concatenated).
    Every name of heads x tails comes out once (exact_concat). If the shapes are not one-to-one (a tail made twice,
    or two shapes sharing one), the tails are written as one sorted part instead."""
    shapes = [[_part(p) for p in s] for s in shapes]
    key = tuple(tuple(tuple(p) for p in s) for s in shapes)
    if key not in _TAILS:  # the same tails come back for every state machine / gait: build their set once
        T, n = set(), 0
        for s in shapes:
            k = 1
            for p in s:
                k *= len(p)
            n += k
            T |= {''.join(x) for x in itertools.product(*s)}
        if len(_TAILS) > 64:
            _TAILS.clear()
        _TAILS[key] = (T, n, {t[:k] for t in T for k in range(1, len(t) + 1)})
    T, n, tpre = _TAILS[key]
    if len(T) != n:
        shapes = [[sorted(T)]]
    for hs, keep in exact_concat(heads, T, tpre):
        if keep is None:
            for s in shapes:
                yield (ds, hs) + tuple(s)
        else:
            yield ds, hs, keep


# ---------------------------------------------------------------- rules
# Each rule yields blocks (dirs, part, part, ...): the candidates are every <dir>/ + one string of each part,
# concatenated (gen-batch writes the parts, namehash / gpuprod multiply them out). Most rules have one names part;
# the large grammars pass their independent pieces as separate parts (concat_blocks) instead of every full name.
def r1_edits(c, NG=300):
    tokc = collections.Counter()
    for n in c.named:
        tokc.update(set(b(n).split('_')))
    GT = [t for t, _ in most_common(tokc, NG)]
    NUMS = {str(k) for k in range(21)} | {'%02d' % k for k in range(21)}
    for i in c.tsm:
        bs = c.sm_names(i)
        if not bs:
            continue
        T = set(GT) | NUMS
        for x in bs:
            T |= set(x.split('_'))
        out = set()
        for x in bs:
            t = x.split('_')
            L = len(t)
            for k in range(L):
                for y in T:
                    out.add('_'.join(t[:k] + [y] + t[k + 1:]))
            for k in range(L + 1):
                for y in T:
                    out.add('_'.join(t[:k] + [y] + t[k:]))
            if L > 1:
                for k in range(L):
                    out.add('_'.join(t[:k] + t[k + 1:]))
            m = re.match(r'^(.*?)(\d+)$', x)
            if m:
                out |= {m.group(1) + str(k).zfill(len(m.group(2))) for k in range(21)}
        yield c.expand(c.sm_dirs(i)), out


def r2_state_affixes(c, NS=120, NP=30):
    SUF = [''] + [s for s, n in most_common(c.suf, NS) if n >= 2]
    PRE = [p for p, n in most_common(c.pre, NP) if n >= 2]
    for i in c.tsm:
        bs = set()
        for sn in c.state_names(i, True):
            bs |= bases(sn)
        if bs:
            yield c.wide_dirs(i), {x + s for x in bs for s in SUF} | {p + x for x in bs for p in PRE}


def r3_subfolders(c, NS=30):
    SUF = [''] + [s for s, n in most_common(c.suf, NS) if n >= 2]
    for i in c.tsm:
        bs = set()
        for sn in c.state_names(i, True):
            bs |= bases(sn)
        if not bs:
            continue
        ds = {r + '/' + s for r in c.roots(i) for s in c.words(i) | set(EXTRA)} - c.wide_dirs(i)
        yield ds, {x + s for x in bs for s in SUF}


# R4's own constants: AV is redefined below as the avatar animation root (upperbody_names, R12, B3 want that value);
# R4 reading AV at run time would build every candidate one folder too high.
AVW = 'content/fac_helldivers/cha_avatar/animation/weapons/'
AVW_FP = 'content/fac_helldivers/fp_cha_avatar/animation/weapons/'  # first-person avatar (caustic_dart_gun/reload)
VERBS = ['reload', 'ammocheck', 'draw', 'holster', 'recoil', 'fire', 'cycle', 'pump', 'open', 'close', 'load', 'firemode',
         'discard', 'sheath', 'overload', 'idle', 'inspect', 'charge', 'chamber', 'unload', 'attack', 'throw', 'melee',
         'reload_exit', 'reload_enter', 'reload_insert', 'reload_loop', 'backpack_connect', 'backpack_disconnect',
         'firemode_switch', 'spin', 'overheat', 'vent', 'cool']
MODS = ['fast', 'prone', 'onehand', 'drum', 'extended', 'exit', 'speedloader', 'spin', 'r', 'l', 'coverwall', 'empty',
        'chambered', 'bck', 'no_aim', 'auto', 'semi', 'burst', '01', '02', 'enter', 'loop', 'crouch', 'tactical']
CORE = ['fast', 'prone', 'onehand', 'drum', 'extended', 'exit']
TV = {'reload', 'ammocheck', 'cycle', 'fire', 'idle', 'draw', 'holster', 'recoil'}
EQ = re.compile(r'^content/fac_helldivers/equipment/(primary_weapons|sidearm_weapons|support_weapons|melee_weapons|throwables|backpacks)/([a-z0-9_]+)/')


def r4_avatar_weapons(c):
    """<base><weapon folder>/<verb>[_<tag>][_<mods>] for base = third-person (AVW) and first-person (AVW_FP) avatar
    weapons folders; weapon folders = named avatar weapon folders of either base + equipment folder names."""
    bases_ = (AVW, AVW_FP)
    wdirs = set()
    for n in c.D.values():
        if n.startswith(bases_) and n.count('/') == 6:
            wdirs.add(n.split('/')[5])
        m = EQ.match(n)
        if m:
            wdirs.add(m.group(2))
    tags = collections.Counter()
    for n in c.named:
        if n.startswith(bases_):
            t = b(n).split('_')
            if t[0] in ('reload', 'ammocheck', 'cycle', 'fire', 'idle'):
                rest = [x for x in t[1:] if x not in MODS]
                if rest:
                    tags['_'.join(rest)] += 1
    MS = {''} | {'_' + m for m in MODS}
    MS |= {'_' + '_'.join(p) for p in itertools.permutations(CORE + ['speedloader', 'coverwall', 'empty', 'r', 'l', 'enter', 'loop'], 2)}
    for L in (3, 4):
        MS |= {'_' + '_'.join(p) for p in itertools.permutations(CORE, L)}

    def forms(w):
        t = w.split('_')
        f = {w, ''.join(t)}
        for k in range(len(t)):
            for j in range(k + 1, len(t) + 1):
                f |= {'_'.join(t[k:j]), ''.join(t[k:j])}
        return f
    MS_small = {''} | {'_' + '_'.join(p) for L in (1, 2) for p in itertools.permutations(CORE, L)}
    have = {base: {n.split('/')[5] for n in c.named if n.startswith(base) and n.count('/') == 6} for base in bases_}
    for wd in sorted(wdirs):
        tg = set(tags) | {''} | forms(wd)
        stems = set()
        for v in VERBS:
            for t in (tg if v in TV else ['']):
                stems.add(v + ('_' + t if t else ''))
            for t in forms(wd):
                stems.add(t + '_' + v)
        by = collections.defaultdict(set)  # bases sharing a modifier set share one product (halves the batch file)
        for base in bases_:
            by[wd in have[base]].add(base + wd)
        for small, ds in by.items():  # stems x modifier sets as parts (the full names were 4 GB of batch file)
            yield from concat_blocks(ds, stems, (MS_small if small else MS,))


def r5_sibling_sets(c):
    V = {b(n) for n in c.named}
    for i in c.tsm:
        yield c.wide_dirs(i), V


def r6_sibling_folders(c):
    bydir = collections.defaultdict(set)
    for n in c.named:
        bydir[d(n)].add(b(n))
    parent = collections.defaultdict(set)
    for x in bydir:
        parent[d(x)].add(x)
    users = collections.defaultdict(set)
    for i in c.sm2a:
        for x in c.sm_dirs(i):
            users[d(x)].add(i)
    for p, kids in sorted(parent.items()):   # sorted: yield order must not depend on the hash seed
        if not re.search(r'/animations?(/|$)', p) or p.endswith('/weapons'):
            continue
        words = set(EXTRA)
        for i in users[p]:
            words |= {x for x in c.words(i) if '/' not in x and len(x) < 24}
        names = set()
        for k in kids:
            names |= bydir[k]
        yield {p + '/' + x for x in words} - kids, names


def r7_slot_product(c, cap=5000000):
    for i in c.tsm:
        ds = c.expand(c.sm_dirs(i))
        bylen = collections.defaultdict(list)
        for x in c.sm_names(i):
            bylen[len(x.split('_'))].append(x.split('_'))
        for L, rows in sorted(bylen.items()):
            if len(rows) < 2:
                continue
            slots = []
            for k in range(L):
                s = {r[k] for r in rows}
                if all(t.isdigit() for t in s):
                    w = max(len(t) for t in s)
                    s |= {str(j).zfill(w) for j in range(13)} | {str(j) for j in range(13)}
                slots.append(sorted(s))
            size = 1
            for s in slots:
                size *= len(s)
            if size <= cap:
                # the slots as parts, '_' glued to the front of every slot after the first (tokens hold no '_', so
                # each name comes out once); at most 12 name parts (13 with the folders): leading slots joined
                parts = [slots[0]] + [['_' + t for t in s] for s in slots[1:]]
                while len(parts) > 12 or (len(parts) > 1 and len(parts[-1]) < 100
                                          and len(parts[-1]) * len(parts[-2]) <= 2000):
                    k = 0 if len(parts) > 12 else len(parts) - 2
                    parts[k:k + 2] = [[x + y for x in parts[k] for y in parts[k + 1]]]
                yield (ds,) + tuple(parts)


def r8_no_named(c):
    V = numvars({b(n) for n in c.named}, 6)
    subc = collections.Counter(re.match(r'.*?/animations?(/[a-z0-9_]+)/', n).group(1) for n in c.named if re.match(r'.*?/animations?(/[a-z0-9_]+)/[^/]*$', n))
    subs = {''} | {s for s, _ in most_common(subc, 20) if not s.startswith('/weapons')}
    for i in c.tsm:
        if c.sm_dirs(i):
            continue
        smn = c.sm_name(i)
        if not smn:
            continue
        parts = smn.split('/')
        un = parts[-1]
        roots = set()
        for k in range(2, len(parts)):
            base = '/'.join(parts[:k])
            for an in ('animation', 'animations'):
                roots |= {base + '/' + an, base + '/' + an + '/' + un}
        VV = V
        if 'female' in un:
            VV = V | {v + '_female' for v in V} | {'female_' + v for v in V}
        yield {r + s for r in roots for s in subs}, VV


def r9_female(c):
    male = {}
    for i, o in enumerate(c.sms):
        n = c.sm_name(i)
        if n:
            male[n] = i
    for i in c.tsm:
        n = c.sm_name(i)
        if not n or 'female' not in n:
            continue
        cands = {male[m] for m in male if m != n and m.replace('_female', '') == n.replace('_female', '')}
        names = set()
        for j in cands | {i}:
            names |= {x + '_female' for x in c.sm_names(j)} | c.sm_names(j)
        ds = c.wide_dirs(i)
        for j in cands:
            ds |= c.wide_dirs(j)
        yield ds, names


_OK = re.compile(r'[a-z0-9_]+$')


def load_events(c):
    """SM event names (thin32, resolved via the dictionary) per SM index, and per state hash the incoming events."""
    if hasattr(c, 'ev'):
        return
    c.T = {}
    for fn in NAMES:
        for line in open(fn, encoding='utf-8', errors='replace'):
            p = line.rstrip('\n').split('\t')
            if len(p) >= 3 and p[0] == 'thin32':
                c.T.setdefault(p[1], p[2])
    extra = os.path.join(CTX, 'events_extra.tsv')  # thin -thin hits of event-name candidates (not in the dictionary:
    if os.path.exists(extra):                      # merge-hits only takes 64-bit names); used as vocabulary only
        for line in open(extra, encoding='utf-8'):
            p = line.rstrip('\n').split('\t')
            if len(p) >= 3 and not line.startswith('#'):
                c.T.setdefault(p[1], p[2])
    fn = os.path.join(CTX, 'sm_events.json')
    smev = json.load(open(fn)) if os.path.exists(fn) else {}
    c.ev, c.inc = {}, {}
    for i, o in enumerate(c.sms):
        e = smev.get(o['sm'], {})
        c.ev[i] = {c.T[x] for x in e.get('events', []) if x in c.T and _OK.match(c.T[x]) and len(c.T[x]) > 2}
        for st, xs in e.get('inc', {}).items():
            c.inc.setdefault(st, set()).update(c.T[x] for x in xs if x in c.T and _OK.match(c.T[x]))


R10_SUF = ([''] + ['_%02d' % i for i in range(1, 13)] + ['_%d' % i for i in range(1, 10)] + ['%02d' % i for i in range(1, 4)] +
           ['_loop', '_enter', '_exit', '_idle', '_start', '_end', '_in', '_out', '_left', '_right', '_fwd', '_bwd', '_back', '_front'])
R10_SUB = ('actions action idle idles locomotion generic stagger staggers hit_react hit_reacts hitreacts death deaths emotes emote '
           'interactions interact talk dialogue base fullbody additive face head misc').split()


def r10_events(c):
    """Event names of the SM (thin hashes, largely resolved) as base names: an SM's events are often its animations'
    names (generic_inspect_hologram_loop, death_normal_3, action_stab_left_1, platform_elevate).
    Folders: the SM's named folders + root x (named subfolders, state-path words, first token of each event)."""
    load_events(c)
    for i in c.tsm:
        dirs = c.sm_dirs(i)
        roots = c.roots(i)
        ev = c.ev.get(i, set())
        tails, words = set(), set()
        for sn in c.state_names(i):
            ps = sn.lower().split('/')
            tails.add(ps[-1])
            words |= {p for p in ps[:-1] if _OK.match(p)}
        female = 'female' in (c.sm_name(i) or '')
        names = set()
        for x0 in ev | tails:
            if not _OK.match(x0):
                continue
            for x in {x0, re.sub(r'_(done|end)$', '', x0)}:
                for g in ('', 'generic_'):
                    for sf in R10_SUF:
                        names.add(g + x + sf)
                        if female:
                            names.add(g + x + sf + '_female')
        sub = set(R10_SUB) | {b(x) for x in dirs} | words | {e.split('_')[0] for e in ev}
        ds = set(dirs)
        for r in roots:
            ds.add(r)
            ds |= {r + '/' + x for x in sub}
        yield ds, names


def r11_bridge(c):
    """Bridge crew (generic_human, officers): generic/generic_<stem>_<N>_<phase>[_female]
    (generic_attention_1_loop_female, generic_salute_1_enter); stems from the events, state tails and named animations
    of every bridge_personnel SM."""
    load_events(c)
    idx = [i for i, o in enumerate(c.sms) if 'bridge_personnel' in (c.sm_name(i) or '')]
    if not any(i in c.tsm for i in idx):
        return
    words = set()
    for i in idx:
        words |= c.ev.get(i, set()) | {sn.lower().split('/')[-1] for sn in c.state_names(i)}
        words |= {x.replace('_female', '') for x in c.sm_names(i)}
    stems = set()
    for w0 in words:
        x = re.sub(r'_(done|repeat)$', '', re.sub(r'^generic_', '', re.sub(r'_female$', '', w0)))
        x = re.sub(r'_\d+$', '', x)
        stems |= {x, re.sub(r'_(enter|exit|loop|idle|start|end)$', '', x)}
        for sep in ('_from_', '_to_'):
            if sep in x:
                stems |= set(x.split(sep))
    stems = {s for s in stems if s and _OK.match(s)}
    ph = ['', '_enter', '_exit', '_loop', '_idle', '_start', '_end', '_in', '_out', '_intro', '_outro']
    num = [''] + ['_%02d' % i for i in range(1, 13)] + ['_%d' % i for i in range(1, 6)]
    names = set()
    for p in ('generic_', ''):
        for s in stems:
            for a in ph:
                for n in num:
                    for x in ('', '_female', '_male'):
                        names.add(p + s + a + n + x)
                        names.add(p + s + n + a + x)
    R = 'content/fac_super_earth/bridge_personnel/'
    ds = {R + 'generic_human/animation/' + f for f in 'generic idle locomotion mechanic timer'.split()}
    for i in idx:
        ds |= c.sm_dirs(i)
    yield ds, names


AV = 'content/fac_helldivers/cha_avatar/animation/'
UB_STANCE = ['standing', 'crouch', 'prone', 'aim_prone', 'back', 'left', 'fwd', 'right', 'carry', 'stand', 'crouching',
             'sitting', 'downed', 'swim', 'jog', 'sprint', 'walk']
UB_SUF = ['', '_left', '_right', '_crouch', '_add', '_01', '_02', '_bck', '_left_bck', '_right_bck', '_fwd', '_prone',
          '_onehand', '_twohand', '_enter', '_exit', '_loop']


def upperbody_names(c):
    """Avatar upper-body grammar: <stance>_<weapon class><suffix> (classes learned from named upperbody files),
    <class>[_crouch|_prone], idle/enter/exit[_add[_0N]], plus every named avatar base name, the avatar SM's events and
    state tails."""
    load_events(c)
    up, allb = set(), set()
    for n in c.named:
        if n.startswith(AV):
            r = n[len(AV):].split('/')
            allb.add(r[-1])
            if r[0] == 'upperbody':
                up.add(r[-1])
    av = [i for i, o in enumerate(c.sms) if o['sm'] == '4d1c334d294dfa97']
    ev, tails = set(), set()
    for i in av:
        ev |= c.ev.get(i, set())
        tails |= {sn.lower().split('/')[-1] for sn in c.state_names(i)}
    cls = set()
    for x in up:
        for p in UB_STANCE:
            if x.startswith(p + '_'):
                cls.add(x[len(p) + 1:])
        t = x.split('_')
        if len(t) > 1 and t[-1] in ('crouch', 'left', 'right', 'add'):
            cls.add('_'.join(t[:-1]))
    cls = {re.sub(r'_(left|right|crouch)$', '', x) for x in cls}
    names = {x for x in up | allb | ev | tails if _OK.match(x)}
    for p in UB_STANCE:
        for k in cls:
            names |= {p + '_' + k + sf for sf in UB_SUF}
        names |= {'%s_%02d' % (p, i) for i in range(1, 6)} | {p + '_add'}
    for k in cls:
        names |= {k, k + '_crouch', k + '_prone'}
    for k in ('idle', 'enter', 'exit', 'loop', 'base', 'hold', 'aim', 'fire', 'add'):
        names |= {k + sf for sf in ('', '_add', '_add_01', '_add_02', '_add_03', '_01', '_02', '_03', '_crouch', '_prone')}
    return names


def r12_upperbody(c):
    """Every known cha_avatar/animation/upperbody/<w>/ folder x the upper-body grammar. Found
    upperbody/admin/{standing,prone}_<class>_{enter,exit} (48) once aim_hip/aim_high/cape/objective were open;
    the folder words themselves come from `big` B3 (upperbody/<every dictionary token>/)."""
    names = upperbody_names(c)
    ds = {d(n) for n in c.named if n.startswith(AV + 'upperbody/')}
    yield ds, names


R13_SUF = [''] + ['_%02d' % i for i in range(1, 13)] + ['_%d' % i for i in range(1, 13)] + ['_left', '_right', '_fwd',
                                                                                          '_bwd', '_loop', '_enter', '_exit', '_idle']


def r13_nested(c):
    """Sibling folders one level deeper: for a named <root>/<group>/<x>/, try <root>/<group>/<w>/ with
    w from the SM's state words, event first tokens and the folder word lists; names = digit-stripped stems of the SM's
    state tails, events and named files x numbers/phases. Written for cha_seaf/animations/seaf/{death,downed,actions,
    weapons}/ (seeded by cha_seaf/animations/civilian/face/blink, from a SEAF big search with token folder pairs)."""
    load_events(c)
    for i in c.tsm:
        nested = set()
        for x in c.sm_dirs(i):
            m = ROOT.match(x)
            if m and m.group(2) and m.group(2).count('/') >= 2:
                nested.add(d(x))
        if not nested:
            continue
        stems = set()
        for w0 in c.ev.get(i, set()) | {sn.lower().split('/')[-1] for sn in c.state_names(i)} | c.sm_names(i):
            if _OK.match(w0):
                stems |= {w0, re.sub(r'_?\d+$', '', w0), re.sub(r'_(done|end)$', '', w0)}
        stems.discard('')
        words = set(R10_SUB) | set(EXTRA) | c.words(i) | {e.split('_')[0] for e in c.ev.get(i, set())}
        words = {x for x in words if _OK.match(x)}
        ds = {g + '/' + x for g in nested for x in words}
        yield ds, {s + sf for s in stems for sf in R13_SUF}


L_MOVE = 'idle walk jog run sprint turn idle_turn start stop strafe step shuffle crawl crouch_walk crouch_jog prone_crawl move'.split()
L_MOD = ['', '_aim', '_low', '_combat', '_relaxed', '_carry', '_injured', '_limp', '_heavy', '_shield', '_onehand',
         '_twohand', '_start', '_stop', '_turn']
L_DIR = ['', '_fwd', '_bwd', '_left', '_right', '_fwd_left', '_fwd_right', '_bwd_left', '_bwd_right', '_left_fwd',
         '_right_fwd', '_back', '_front', '_90', '_180', '_left_90', '_right_90', '_left_180', '_right_180']
L_NUM = ['', '_01', '_02', '_03', '_04', '_05', '_1', '_2', '_3']
L_PH = ['', '_start', '_stop', '_loop', '_enter', '_exit', '_turn', '_left_foot', '_right_foot']


def r14_locomotion(c):
    """Locomotion grammar <move><mod><dir><phase><num> (walk_aim_fwd_left_01, jog_start_bwd_right_01,
    idle_turn_bwd_left, sprint_fwd_02) in every named folder with 'locomotion' in its path that belongs to an SM with
    unnamed animations. 393k names per folder. 43 names in cha_seaf/animations/seaf/locomotion/stand/."""
    names = {m + md + dr + p + n for m in L_MOVE for md in L_MOD for dr in L_DIR for n in L_NUM for p in L_PH}
    ds = set()
    for i in c.tsm:
        ds |= {x for x in c.sm_dirs(i) if '/locomotion' in x}
    yield ds, names


TP_SUF = (['', '_into', '_outof', '_loop', '_enter', '_exit', '_idle', '_left', '_right', '_fwd', '_bwd'] +
          ['_%02d' % i for i in range(1, 11)] + ['_%d' % i for i in range(1, 6)])


def token_set(c, i):
    """Single-word tokens of an SM: its events, state paths, and the names (folders + file names) under its roots."""
    load_events(c)
    tok = collections.Counter()
    for e in c.ev.get(i, set()):
        tok.update(e.split('_'))
    for sn in c.state_names(i):
        for p in sn.lower().split('/'):
            tok.update(p.split('_'))
    roots = c.roots(i)
    for n in c.named:
        if any(n.startswith(r + '/') for r in roots):
            tok.update(b(n).split('_'))
    return collections.Counter({t: k for t, k in tok.items() if re.fullmatch(r'[a-z]+', t) and len(t) > 1})


def r15_token_pairs(c):
    """Token products: <t1>[_<t2>]<suffix> with t from token_set(SM), in the SM's named folders. The
    3-token version with group x token folders is `big` B4 (it found seaf/actions/idle_react_helldiver_NN,
    seaf/hit_reacts/idle_suppressed_left_NN, seaf/crouch/, seaf/vehicles/frv/, generic_human cheer/, robotics/,
    admiral/, generic_standing_terminal_work_N[_female]). The 80 most frequent tokens."""
    for i in c.tsm:  # every SM with an unnamed animation (the SMs with < 10 add 8% to the rule's 5e7)
        ds = c.sm_dirs(i)
        if not ds:
            continue
        tok = [t for t, _ in most_common(token_set(c, i), 80)]
        names = {t1 + t2 + sf for t1 in tok for t2 in [''] + ['_' + t for t in tok] for sf in TP_SUF}
        if 'female' in (c.sm_name(i) or '') or 'bridge_personnel' in (c.sm_name(i) or ''):
            names |= {x + '_female' for x in names} | {'generic_' + x for x in names}
        yield ds, names


CS_DIRS = ['content/cutscenes/%s/animation' % u for u in ('camera_unit', 'cutscene_destroyer', 'cutscene_hellpod',
                                                          'cutscene_shuttle')]


def r16_cutscenes(c):
    """Cutscene SMs (camera_unit, cutscene_destroyer, cutscene_hellpod = SM e93e9835bce95d4a, cutscene_shuttle =
    SM dfda431b0f4cc2c3): the state's event IS the file name, and the SMs share events/state names, so every stem of a
    named cutscene file (alt/number/phase stripped) x alt0..9 x _01.._08 x phases goes to all four folders
    (cutscene_launch_alt3_02, cutscene_drop_alt1_04_loop, extraction_alt2_enter, cutscene_destroyer_departure_alt1_03)."""
    stems = set()
    for n in c.named:
        if n.startswith('content/cutscenes/'):
            stems.add(re.sub(r'(_alt\d+)?(_\d+)?(_loop|_enter|_exit|_idle)?$', '', b(n)))
    alts = [''] + ['_alt%d' % k for k in range(10)]
    nums = [''] + ['_%02d' % k for k in range(1, 9)] + ['_%d' % k for k in range(1, 5)]
    ph = ['', '_loop', '_enter', '_exit', '_idle']
    yield set(CS_DIRS), {s + a + n + p for s in stems for a in alts for n in nums for p in ph}


def r17_antonyms(c):
    """R17: one token of a named base name -> its un-/de- antonym, in the SM's folders."""
    def ant(t):
        out = {'un' + t, 'de' + t}
        for p in ('un', 'de', 'dis', 'in'):
            if t.startswith(p) and len(t) > len(p) + 2:
                out.add(t[len(p):])
        return out
    for i in c.tsm:
        bs = c.sm_names(i)
        if not bs:
            continue
        out = set()
        for x in bs:
            t = x.split('_')
            for k in range(len(t)):
                for y in ant(t[k]):
                    out.add('_'.join(t[:k] + [y] + t[k + 1:]))
        yield c.expand(c.sm_dirs(i)), out


R19_FAM = [['fwd', 'bck', 'lft', 'rgt', 'bwd'], ['forward', 'back', 'left', 'right', 'backward', 'front'],
           ['front', 'back', 'left', 'right'], ['f', 'b', 'l', 'r'], ['light', 'heavy', 'medium', 'small', 'large', 'massive'],
           ['up', 'down'], ['enter', 'exit', 'loop', 'idle'], ['standing', 'crouching', 'prone'],
           ['stand', 'crouch', 'prone'], ['walk', 'jog', 'run', 'sprint'], ['hostile', 'guarding', 'engaged', 'combat'],
           ['45', '90', '135', '180']]
R19_EXT = [['45', '90', '135', '180', '30', '60'], ['minor', 'major'], ['small', 'big', 'large']]  # the grid fill (see r19_family_grid)


def r19_family_grid(c, cap=4000):
    """R19: per SM, every named basename with each token swapped within its family at the same time (cartesian,
    capped): directions (fwd/bck/lft/rgt, left/right/back/front, l/r/f/b), sizes (light/heavy/small/large/...),
    phases, stances, gaits, moods, angles, speeds <n>mps (0-30), numbers 1-6 kept in their width. Finds the rest of a
    grid from one member (cha_scavenger walk_slow_2mps_<dir>_<base|guard>, add_hit_<dir>_<light|heavy>_<NN> in
    jet_champion / guy_staff, root_1mps_<fwd|bck>_<lft|rgt>).
    The grid fill (R19_EXT, for the grids around B6 grid-cell hits): angles 30/60, minor/major, small/big/large and
    word+digit tokens (attack1 -> attack2 .. attack6, var1, alt1) too; a name whose grid passes the cap with these keeps
    the base families (so it still gets its base grid)."""
    def alts(t, ext):
        out = {t}
        for f in R19_FAM + (R19_EXT if ext else []):
            if t in f:
                out |= set(f)
        m = re.fullmatch(r'(\d{1,2})mps', t)
        if m:  # 0-30 (10mps, 14mps are in the index)
            out |= {'%dmps' % k for k in range(31)}
        if re.fullmatch(r'0?\d', t):
            out |= {('%02d' if len(t) == 2 else '%d') % k for k in range(1, 7)}
        m = re.fullmatch(r'([a-z]{3,})(\d)', t)
        if m and ext:
            out |= {'%s%d' % (m.group(1), k) for k in range(1, 7)}
        return sorted(out)
    for i in c.tsm:
        ds = c.sm_dirs(i)
        if not ds:
            continue
        names = set()
        for n in c.sm_names(i):
            for ext in (True, False):
                A_ = [alts(t, ext) for t in n.split('_')]
                tot = 1
                for a in A_:
                    tot *= len(a)
                if 1 < tot <= cap:
                    names |= {'_'.join(p) for p in itertools.product(*A_)}
                    break
        if names:
            yield ds, names


FACE_SUBS = ['', '/face', '/facial', '/phonemes', '/face/phonemes']
R20_SUF = [''] + ['_%02d' % k for k in range(1, 6)] + ['_%d' % k for k in range(1, 6)] + [
    '_left', '_right', '_up', '_down', '_loop', '_idle']


def anim_roots(c, skip=frozenset()):
    """Every '.../animation(s)' root of a named animation (names in `skip` left out: the hold-out test)."""
    return {m.group(1) for n in c.named if n not in skip for m in [ROOT.match(d(n))] if m}


def r20_state_names(c, i):
    """Lowercase base names from an SM's resolved state paths (Phonemes/mbp -> mbp, phonemes_mbp; Group_State/blink ->
    blink) x a few numbers / directions / phases."""
    bs = set()
    for sn in c.state_names(i):
        if sn.rsplit('/', 1)[-1].lower() in ('empty', 'empty_state', 'null'):
            continue
        bs |= {x for x in bases(sn) if _OK.match(x) and not x.startswith('group_state')}
    return {x + s for x in bs for s in R20_SUF}


def r20_unnamed_sms(c):
    """R20: SMs with neither a resource name nor a named clip (R8 skips them: it needs the
    SM's name for its roots). 10 SMs / 118 clips on build 26568081, e.g. the two face SMs 6f640ac6a0263c9f and
    ab6705c217398b6c (states Phonemes/{ai,e,fv,l,mbp,o,rest,tsh,u}, Eye_Tracking, Group_State/blink) and turret SMs
    (yaw, pitch, fire). Candidates: every animation root of the index x {'', /face, /facial, /phonemes,
    /face/phonemes} x the SM's state base names (r20_state_names)."""
    ds = None
    for i in c.tsm:
        if c.sm_name(i) or c.sm_dirs(i):
            continue
        names = r20_state_names(c, i)
        if not names:
            continue
        if ds is None:
            ds = {r + s for r in anim_roots(c) for s in FACE_SUBS}
        yield ds, names


# ---------------------------------------------------------------- R21-R24: shapes from a vocabulary-free sibling solve
TASK_RE = re.compile(r'^(.*?)_(\d+)(?:_(enter|exit|idle|loop(?:_\d+)?))?$')
TASK_NUM = ['', '_01', '_02', '_03', '_04', '_1', '_2']
TASK_PH = ['', '_enter', '_exit', '_idle', '_loop'] + ['_loop_%02d' % k for k in range(1, 6)]


def task_vocab(c):
    """(stems, leaves) learned from every named clip in a .../tasks/ folder and every clip whose leaf starts with
    task_: stems = the part before _<NN>[_<phase>] (task_scavenge, task_praying, guard_sentry), each also as
    task_<verb> / <verb>; leaves = the leaves as they are (eating1, sleeping, work_weld_1, task_tamper_crouching)."""
    stems, leaves = set(), set()
    for n in c.named:
        leaf = b(n)
        if not (d(n).endswith('/tasks') or leaf.startswith('task_')):
            continue
        leaves.add(leaf)
        m = TASK_RE.match(leaf)
        s = m.group(1) if m else leaf
        v = s[5:] if s.startswith('task_') else s
        if v and _OK.match(v):
            stems |= {'task_' + v, v}
    return stems, leaves


def task_dirs(c):
    """<root>/tasks for every SM with unnamed clips: the roots its named clips use, or both animation/animations
    under its unit folder (an SM without named clips)."""
    ds = set()
    for i in c.tsm:
        rs = c.roots(i) | c.unit_roots(i)
        ds |= {r + '/tasks' for r in rs}
    return ds


def r21_tasks(c):
    """R21 tasks grammar: every known task stem (task_scavenge, task_investigate, task_praying, guard_sentry, ...)
    x _<NN> x {'', enter, exit, idle, loop, loop_NN} and every known tasks-folder leaf (+ number variants), in the
    tasks folder of every unit with unnamed clips (named tasks folder or not). One solve find (task_scavenge_01_enter
    in one bug) becomes every phase in every unit the next round; the verb from nowhere is `big` B8 (dictionary)."""
    stems, leaves = task_vocab(c)
    load_events(c)
    for i in c.tsm:  # the SM's own task_ events (task_done -> stripped) as stems too
        for e in c.ev.get(i, set()):
            if e.startswith('task_'):
                e = re.sub(r'_(done|end|start|begin)$', '', e)
                if e != 'task':
                    stems |= {e, e[5:]}
    names = {s + n + p for s in stems for n in TASK_NUM for p in TASK_PH} | numvars(leaves, 6)
    ds = task_dirs(c)
    if ds and names:
        yield ds, names


# directions: one slot = a maximal run of direction tokens (fwd, fwd_lft, fwdlft, back_right, left_bck ...)
D_ABBR = ['fwd', 'bck', 'bwd', 'lft', 'rgt']
D_LONG = ['forward', 'backward', 'back', 'front', 'left', 'right', 'fwd', 'bwd']
D_FUSED = re.compile(r'(fwd|bck|bwd|back|front)(lft|rgt|left|right)|(lft|rgt|left|right)(fwd|bck|bwd|back|front)')


def _dir_alts():
    ab = set(D_ABBR)
    for f in ('fwd', 'bck', 'bwd'):
        for s in ('lft', 'rgt'):
            ab |= {f + s, s + f, f + '_' + s, s + '_' + f}  # fused (jog_combat_6mps_fwdlft) and split (bck_lft, left_bck)
    lo = set(D_LONG)
    for f in ('front', 'back', 'fwd', 'bwd', 'forward', 'backward'):
        for s in ('left', 'right'):
            lo |= {f + '_' + s, s + '_' + f}
    return ab, lo


D_ALT_ABBR, D_ALT_LONG = _dir_alts()
D_ATOM = set(D_ABBR) | set(D_LONG)


def dir_slots(tokens):
    """[(start, end)] of the direction runs in a token list (a fused token is a run of one)."""
    out, k = [], 0
    while k < len(tokens):
        if tokens[k] in D_ATOM or D_FUSED.fullmatch(tokens[k]):
            j = k
            while j + 1 < len(tokens) and (tokens[j + 1] in D_ATOM or D_FUSED.fullmatch(tokens[j + 1])) and j - k < 1:
                j += 1
            out.append((k, j + 1))
            k = j + 1
        else:
            k += 1
    return out


def r22_directions(c, cap=20000):
    """R22 direction grid (solve find jog_combat_6mps_fwdlft[_turn_lft|_turn_rgt]): every named clip of an SM with
    unnamed clips, with each direction run (up to three: move direction, turn direction ...) replaced by every
    direction of its style at once: abbreviated fwd/bck/bwd/lft/rgt + fused diagonals fwdlft, bckrgt, lftfwd ... +
    split diagonals fwd_lft, left_bck ...; long forward/back/front/left/right + front_left, left_back ... (mixed
    runs take both). R19 cannot do this: the family grid of a 6-token locomotion name passes its cap and is skipped,
    and no family held the fused forms."""
    for i in c.tsm:
        ds = c.sm_dirs(i)
        if not ds:
            continue
        names = set()
        for x in c.sm_names(i):
            t = x.split('_')
            sl = dir_slots(t)[:3]
            if not sl:
                continue
            alts = []
            for a, z in sl:
                run = t[a:z]
                ab = all(y in D_ALT_ABBR or (D_FUSED.fullmatch(y) and not re.search('left|right|back|front', y)) for y in run)
                lo = all(y in D_ALT_LONG for y in run)
                alts.append(sorted(D_ALT_ABBR if ab and not lo else D_ALT_LONG if lo and not ab else D_ALT_ABBR | D_ALT_LONG))
            tot = 1
            for al in alts:
                tot *= len(al)
            if tot > cap:
                alts = alts[:1]
            for combo in itertools.product(*alts):
                out, k = [], 0
                for (a, z), y in zip(sl, combo):
                    out += t[k:a] + [y]
                    k = z
                out += t[k:]
                names.add('_'.join(out))
        if names:
            yield c.expand(ds), names


SIB_PH = re.compile(r'^(.*?)_(enter|exit|idle|loop|loop_\d+|start|end|in|out)$')


def r23_sibling_units(c):
    """R23 sibling units: every named clip's path below its animation root (<sub>/.../<leaf>, any depth) under the
    root of every SM with unnamed clips (roots of its named clips, else both forms under its unit folder), and the
    same with the leaf's phase swapped (enter/exit/idle/loop/loop_NN/start/end). R5 only moves leaves into one-level
    subfolders; this keeps deeper paths (locomotion/additive/, tasks/...) and fills a missing phase in the same step
    (cha_warrior tasks/task_scavenge_01_exit -> cha_boomer, cha_hunter ...)."""
    rels = set()
    for n in c.named:
        m = ROOT.match(d(n))
        if not m or (m.group(2) or '').startswith('/weapons'):
            continue
        rel = (m.group(2) or '').lstrip('/')
        leaf = b(n)
        ls = {leaf}
        mm = SIB_PH.match(leaf)
        if mm:
            ls |= {mm.group(1) + p for p in TASK_PH}
        rels |= {(rel + '/' if rel else '') + x for x in ls}
    roots = set()
    for i in c.tsm:
        if c.sms[i]['sm'] == '4d1c334d294dfa97':  # the avatar has its own grammar rules
            continue
        roots |= c.roots(i) | c.unit_roots(i)
    if roots and rels:
        yield roots, rels


def inflect(w):
    """-> {past, -ing forms} of a word (depart -> departed, departing; limp -> limped, limping; guard -> guarded)."""
    out = {w + 'ed', w + 'ing'}
    if w.endswith('e'):
        out |= {w + 'd', w[:-1] + 'ing'}
    if len(w) >= 3 and w[-1] not in 'aeiouwxy' and w[-2] in 'aeiou' and w[-3] not in 'aeiou':
        out |= {w + w[-1] + 'ed', w + w[-1] + 'ing'}
    if w.endswith('y') and len(w) > 2 and w[-2] not in 'aeiou':
        out.add(w[:-1] + 'ied')
    return out


def r24_inflected_swap(c):
    """R24 same-inflection swap (solve finds ranged_limping_idle beside ranged_guarding_idle, state base/States/Limp;
    cutscene_shiphub_departed_idle_01 beside cutscene_shiphub_arrived_idle_01 and cutscene_shiphub_depart_01): a
    token of a named clip that ends in -ing / -ed is replaced by the same inflection of every word of the SM (its
    clips' tokens, its state path words, its events' tokens), in the SM's folders."""
    load_events(c)
    for i in c.tsm:
        bs = c.sm_names(i)
        if not bs:
            continue
        voc = set()
        for x in bs:
            voc |= set(x.split('_'))
        for sn in c.state_names(i):
            for p in sn.lower().split('/'):
                voc |= set(p.split('_'))
        for e in c.ev.get(i, set()):
            voc |= set(e.split('_'))
        voc = {w for w in voc if w.isalpha() and len(w) >= 3}
        ing, ed = set(), set()
        for w in voc:
            for f in inflect(w):
                (ing if f.endswith('ing') else ed).add(f)
        out = set()
        for x in bs:
            t = x.split('_')
            for k, y in enumerate(t):
                al = ing if y.endswith('ing') and len(y) > 5 else ed if y.endswith('ed') and len(y) > 4 else None
                if al:
                    out |= {'_'.join(t[:k] + [z] + t[k + 1:]) for z in al}
        if out:
            yield c.expand(c.sm_dirs(i)), out


FPA = 'content/fac_helldivers/fp_cha_avatar/animation/'
FP_SUBS = ['reloads', 'weapons', 'reload', 'ammocheck', 'ammochecks', 'ammo_check', 'inspect', 'draw', 'draws', 'holster',
           'holsters', 'equip', 'fire', 'firing', 'cycle', 'cycles', 'actions', 'misc', 'special', 'melee', 'throw', 'throws']
FP_MODS = ['fast', 'drum', 'onehand', 'onehanded', 'exit', 'extended', 'empty', 'speedloader', 'l', 'r', 'left', 'right',
           'buffer', 'neutral', 'launcher', 'shotgun', 'enter', 'loop', 'tactical']


def _runs(w):
    """Contiguous token runs of a folder name, with and without '_', and each run with one '_' put in or taken out
    (revolver_pistol -> revolver; marksmanrifle -> marksman_rifle; assault_rifle_large_calibre_01 -> without _01)."""
    t, f = w.split('_'), set()
    for k in range(len(t)):
        for j in range(k + 1, len(t) + 1):
            f |= {'_'.join(t[k:j]), ''.join(t[k:j])}
    for x in list(f):
        if '_' not in x:
            f |= {x[:i] + '_' + x[i:] for i in range(2, len(x) - 1)}
    return {x for x in f if len(x) > 2}


def r25_fp_weapon_folders(c):
    """First-person avatar weapon clips: <fp animation root>/<sub>/<weapon alias>/<leaf> (206
    reloads under fp_cha_avatar/animation/reloads/, which R4's weapons/ base cannot reach). The alias is the
    third-person weapon folder or a run of its tokens; the leaf is the third-person leaf with tokens dropped (the weapon
    name and _prone), or reload + modifiers. Yield 1: per third-person folder, its aliases x its own leaves' token
    subsequences, under every sub. Yield 2: every alias of every weapon x the leaves first-person clips already use,
    under the subs that hold names."""
    byw, fpsub, fpleaf, fpdir = collections.defaultdict(set), set(), set(), set()
    eq = set()
    for n in c.D.values():
        if n.startswith(AVW) and n.count('/') == 6:
            byw[n.split('/')[5]].add(b(n))
        elif n.startswith(FPA) and n.count('/') == 6:
            fpsub.add(n.split('/')[4])
            fpdir.add(n.split('/')[5])
            fpleaf.add(b(n))
        m = EQ.match(n)
        if m:
            eq.add(m.group(2))
    subs = sorted(set(FP_SUBS) | fpsub)
    generic = {'reload', 'ammocheck'} | fpleaf
    for L in (1, 2, 3):
        generic |= {v + '_' + '_'.join(p) for v in ('reload', 'ammocheck') for p in itertools.permutations(FP_MODS, L)
                    if L < 3 or set(p) <= set(FP_MODS[:8])}
    allal = set(fpdir)
    for w, lfs in sorted(byw.items()):
        first = w.split('_')[0]
        al = _runs(w) | {t for t in fpdir if t in w or w in t or t.split('_')[0] == first}
        allal |= al
        ls = set()
        for lf in lfs:
            tk = lf.split('_')
            if len(tk) <= 9:
                for k in range(1, len(tk) + 1):
                    ls |= {'_'.join(x) for x in itertools.combinations(tk, k)}
        yield {FPA + s + '/' + a for s in subs for a in al}, ls
    for w in eq:
        allal |= _runs(w)
    yield {FPA + s + '/' + a for s in sorted(fpsub | {'reloads', 'weapons'}) for a in allal}, generic


AZ = 'abcdefghijklmnopqrstuvwxyz'


def respell(w, typos=True):
    """A word as the artists may have written it: '_' taken out, one '_' put in, and one letter added or dropped
    (flamethrower -> flamerthrower, stratagem_ball -> stratagemball, shouldermounted -> shoulder_mounted)."""
    out = {w, w.replace('_', '')}
    t = w.split('_')
    for k in range(1, len(t)):
        out.add('_'.join(t[:k - 1] + [t[k - 1] + t[k]] + t[k + 1:]))
    j = w.replace('_', '')
    out |= {j[:i] + '_' + j[i:] for i in range(2, len(j) - 1)}
    if typos:
        for i in range(len(w) + 1):
            out |= {w[:i] + ch + w[i:] for ch in AZ}
            if i < len(w):
                out.add(w[:i] + w[i + 1:])
    out.discard('')
    return out


def r26_blend_respell(c, cap=30000000):
    """Blend-slot respelling (14 avatar clips). A state that holds named and unnamed
    clips is a set over one varying word (the weapon class in the avatar's upper-body blends). Words = the varying part
    of the named clips of every state of the state machine (what is left of a leaf after the tokens its state siblings
    share at the front and the back). Templates = named clips of the mixed states, cut around any such word. Candidates
    = template x respell(word). Over `cap` per state machine the letter typos are left out."""
    for i in c.tsm:
        words, mixed = set(), []
        for l in c.sms[i]['layers']:
            for s in l:
                nm = [c.nh[a] for a in s['anims'] if a in c.nh]
                if not nm:
                    continue
                if any(a in c.unn for a in s['anims']):
                    mixed.append(nm)
                grp = collections.defaultdict(list)
                for n in nm:
                    grp[d(n)].append(b(n).split('_'))
                for rows in grp.values():
                    if len(rows) < 3:
                        continue
                    p = 0
                    while all(len(r) > p + 1 and r[p] == rows[0][p] for r in rows):
                        p += 1
                    q = 0
                    while all(len(r) > p + q + 1 and r[-1 - q] == rows[0][-1 - q] for r in rows):
                        q += 1
                    for r in rows:
                        v = r[p:len(r) - q]
                        if 1 <= len(v) <= 3:
                            words.add('_'.join(v))
        words = {w for w in words if len(w) > 2 and not w.isdigit()}
        if not words or not mixed:
            continue
        tpl = set()
        for nm in mixed:
            for n in nm:
                leaf = b(n)
                for w in words:
                    k = leaf.find(w)
                    while k >= 0:
                        e = k + len(w)
                        if (k == 0 or leaf[k - 1] == '_') and (e == len(leaf) or leaf[e] == '_'):
                            tpl.add((d(n), leaf[:k], leaf[e:]))
                        k = leaf.find(w, k + 1)
        if not tpl:
            continue
        V = set()
        for w in words:
            V |= respell(w)
        if len(V) * len(tpl) > cap:
            V = set()
            for w in words:
                V |= respell(w, typos=False)
        for dr, pre, suf in sorted(tpl):
            yield {dr}, {pre + v + suf for v in V}


SG_GAIT = ['walk', 'run', 'jog', 'strafe', 'sprint', 'move', 'crawl']
SG_DIR = ['fwd', 'bck', 'lft', 'rgt', 'bwd', 'back', 'left', 'right', 'forward', 'backward', 'fwd_lft', 'fwd_rgt', 'bck_lft',
          'bck_rgt', 'fwd_left', 'fwd_right', 'bck_left', 'bck_right', 'bwd_left', 'bwd_right', 'bwd_lft', 'bwd_rgt']
SG_TURN = [''] + ['_turn_%s%s' % (s, a) for s in ('left', 'right', 'lft', 'rgt') for a in ('', '_45', '_90', '_180')]


def r27_speed_grid(c):
    """Speed-first walk grids (48 walker clips, locomotion/walk_4mps_focused_fwd_turn_left_90).
    <gait>_<N>mps[_<mode>]_<dir>[_turn_<side>[_<angle>]] and <gait>[_<mode>]_<N>mps_<dir>..., mode = a word of the
    names of the states that hold unnamed clips, in the state machine's locomotion folders (known ones, and
    <root>/locomotion). R22 needs a named clip of the grid to start from; this one does not."""
    for i in c.tsm:
        modes = {''}
        for sn in c.state_names(i, True):
            for p in sn.lower().split('/'):
                modes |= {t for t in p.split('_') if len(t) > 2 and not t.isdigit() and not t.endswith('mps')}
        if len(modes) > 60:
            continue
        ds = {x for x in c.sm_dirs(i) if '/locomotion' in x} | {r + '/locomotion' for r in c.roots(i)}
        if not ds:
            continue
        heads = set()
        for g in SG_GAIT:
            for n in range(1, 9):
                for m in modes:
                    heads |= {'%s_%dmps%s' % (g, n, '_' + m if m else ''), '%s%s_%dmps' % (g, '_' + m if m else '', n)}
        # heads x (_<dir><turn>) as two parts, not every full name (0.9 GB of batch file)
        yield from concat_blocks(ds, heads, ({'_' + dr + t for dr in SG_DIR for t in SG_TURN},))


TIP_MODE = ['', 'combat', 'guarding', 'hostile', 'limping', 'ranged', 'melee', 'alert', 'idle', 'passive', 'aggressive',
            'relaxed', 'patrol', 'hurt', 'injured', 'enraged', 'ranged_limping', 'melee_limping', 'combat_limping']
TIP_STANCE = ['', 'crawl', 'walk', 'fly', 'burrow', 'stand', 'crouch', 'run', 'hover', 'swim']
TIP_SIDE = ['lft', 'rgt', 'left', 'right', 'l', 'r']
TIP_DEG = ['45', '60', '90', '120', '135', '180']
TIP_SUF = ['', '_hurt', '_alt1', '_alt2', '_01', '_02']
SG2_GAIT = SG_GAIT + ['charge', 'fly', 'hover', 'limp', 'trot', 'gallop', 'stalk']
SG2_DIR = ['fwd', 'bck', 'lft', 'rgt', 'bwd', 'back', 'left', 'right']
SG2_TURN = [''] + ['_turn_%s_%s' % (s, a) for s in ('left', 'right', 'lft', 'rgt') for a in ('45', '90', '180')]


def _mode_words(c, i, extra=()):
    """Words and adjacent word pairs of the names of the states that hold unnamed clips (lower case)."""
    out = set(extra)
    for sn in c.state_names(i, True):
        for p in sn.lower().split('/'):
            t = [x for x in p.split('_') if x and not x.isdigit() and not x.endswith('mps')]
            out |= {x for x in t if len(x) > 2}
            out |= {t[k] + '_' + t[k + 1] for k in range(len(t) - 1)}
    return out


def r28_turn_in_place(c):
    """Turn-on-the-spot sets (37 clips of six units, a word no list had):
    [<mode>_][<stance>_]turn_in_place{'' | _0 | _<side>[_<deg>] | _<deg>_<side>}[_hurt|_altN|_0N], mode = a state word
    or a usual one, in the state machine's folders and <root>/{locomotion,idle,turn,turns,actions}."""
    tails = {'', '_0'}
    for s in TIP_SIDE:
        tails.add('_' + s)
        tails |= {'_%s_%s' % (s, g) for g in TIP_DEG} | {'_%s_%s' % (g, s) for g in TIP_DEG}
    tails = {t + x for t in tails for x in TIP_SUF}
    for i in c.tsm:
        modes = _mode_words(c, i, TIP_MODE)
        if len(modes) > 400:
            continue
        ds = c.wide_dirs(i) | {r + '/' + s for r in c.roots(i) for s in ('locomotion', 'idle', 'turn', 'turns', 'actions')}
        heads = {(m + '_' if m else '') + (s + '_' if s else '') + 'turn_in_place' for m in modes for s in TIP_STANCE}
        yield from concat_blocks(ds, heads, (tails,))  # heads x tails as parts, not every full name
        # mode and weapon class AFTER the phrase (conscript: turn_in_place_combat_heavy_left_90,
        # turn_in_place_guarding_pistol_turn_left_180, turn_in_place_guarding_turn_0)
        after = {'_0', '_turn_0'} | {'%s_%s_%s' % (p, s, g) for p in ('', '_turn') for s in TIP_SIDE[:4] for g in TIP_DEG}
        cls = [''] + sorted(m for m in modes if m)
        if len(cls) <= 250:
            heads = {'turn_in_place_' + m + ('_' + k if k else '') for m in TIP_MODE[1:13] for k in cls}
            yield from concat_blocks(ds, heads, (after,))


SC_DIR = ['fwd', 'bck', 'lft', 'rgt', 'fwd_lft', 'fwd_rgt', 'bck_lft', 'bck_rgt']
SC_TURN = [''] + ['_turn_%s%s' % (s, a) for s in ('lft', 'rgt', 'left', 'right') for a in ('_90', '_180')]


def r30_mode_class_grid(c):
    """Strafe grids with two mode words and a weapon class (conscript, 108 clips):
    <gait>_<mode>[_focused][_<class>]_<N>mps_<dir>[_turn_<side>_<deg>]; mode from the usual list, class = a word or
    word pair of the names of the states that hold unnamed clips; in the state machine's locomotion folders."""
    for i in c.tsm:
        loc = {x for x in c.sm_dirs(i) if '/locomotion' in x} | {r + '/locomotion' for r in c.roots(i)}
        cls = [''] + sorted(_mode_words(c, i))
        if not loc or len(cls) > 120:
            continue
        heads = {'%s_%s%s%s' % (g, m, f, '_' + k if k else '') for g in ('walk', 'jog', 'run', 'strafe')
                 for m in TIP_MODE[1:8] for f in ('', '_focused') for k in cls}
        # heads x (_<N>mps_<dir><turn>) as two parts, not every full name (1.7 GB of batch file)
        yield from concat_blocks(loc, heads, ({'_%dmps_%s%s' % (n, dr, t) for n in range(1, 9) for dr in SC_DIR
                                               for t in SC_TURN},))


def r29_speed_words(c):
    """Speed words in the sibling word orders (charge_7mps_fwd_turn_left_90_alt1,
    charge_enter_9mps, ranged_limping_walk_fwd_6mps_turn_left_45): [<mode>_]<gait>_<dir>_<N>mps[_turn..][_suffix],
    [<mode>_]<gait>_<N>mps_<dir>..., [<mode>_]<gait>_{enter,exit,start,stop}[_<N>mps][_suffix]; folders = the state
    machine's locomotion folders, <root>/locomotion and <root>/locomotion/<gait>."""
    for i in c.tsm:
        modes = _mode_words(c, i, TIP_MODE)
        if len(modes) > 160:
            continue
        loc = {x for x in c.sm_dirs(i) if '/locomotion' in x} | {r + '/locomotion' for r in c.roots(i)}
        if not loc:
            continue
        sps = ['%dmps' % n for n in range(1, 13)]
        # the tails after <mode>_<gait> as two shapes of independent parts (the full names were 19 GB of batch file):
        # _<dir>_<N>mps | _<N>mps_<dir>  x  [_turn_<side>_<deg>][_suffix];  _<phase>_<N>mps<suffix> | _<phase><event><suffix>
        core = {'_%s_%s' % (dr, sp) for dr in SG2_DIR for sp in sps} | {'_%s_%s' % (sp, dr) for dr in SG2_DIR for sp in sps}
        turn = {t + x for t in SG2_TURN for x in TIP_SUF}
        phase = ({'_%s_%s%s' % (ph, sp, x) for ph in ('enter', 'exit', 'start', 'stop') for sp in sps for x in TIP_SUF}
                 | {'_%s%s%s' % (ph, e, x) for ph in ('enter', 'exit', 'start', 'stop', 'loop')
                    for e in ('', '_death', '_stagger', '_hit', '_impact', '_stun') for x in TIP_SUF})
        for g in SG2_GAIT:
            heads = {(m + '_' if m else '') + g for m in modes}
            yield from concat_blocks(loc | {x + '/' + g for x in loc}, heads, (core, turn), (phase,))


RULES = [('R1 one-token edit', r1_edits), ('R2 state x affixes', r2_state_affixes), ('R3 subfolders', r3_subfolders),
         ('R4 avatar weapons', r4_avatar_weapons), ('R5 sibling verb sets', r5_sibling_sets),
         ('R6 sibling folders', r6_sibling_folders), ('R7 slot product', r7_slot_product),
         ('R8 no-named SMs', r8_no_named), ('R9 female', r9_female), ('R10 events as names', r10_events),
         ('R11 bridge crew', r11_bridge), ('R12 avatar upperbody', r12_upperbody),
         ('R13 nested sibling folders', r13_nested), ('R14 locomotion grammar', r14_locomotion),
         ('R15 token pairs', r15_token_pairs), ('R16 cutscenes', r16_cutscenes),
         ('R17 un- antonyms', r17_antonyms),
         ('R19 family grid', r19_family_grid), ('R20 unnamed SMs', r20_unnamed_sms),
         ('R21 tasks grammar', r21_tasks), ('R22 direction grid', r22_directions),
         ('R23 sibling units', r23_sibling_units), ('R24 inflected swap', r24_inflected_swap),
         ('R25 fp weapon folders', r25_fp_weapon_folders), ('R26 blend respell', r26_blend_respell),
         ('R27 speed grid', r27_speed_grid), ('R28 turn in place', r28_turn_in_place),
         ('R29 speed words', r29_speed_words), ('R30 mode class grid', r30_mode_class_grid)]


def emit_rules(c, E=None):
    """Every rule block through E (common.Emit: text lines for gen, products for gen-batch; the same candidates either
    way), or only counted (E None). Prints each rule's candidate count on stderr."""
    for label, rule in RULES:
        n = 0
        for blk in rule(c):
            ds, parts = [x + '/' for x in ordered(blk[0])], [_part(p) for p in blk[1:]]
            if E is None:
                k = len(ds)
                for p in parts:
                    k *= len(p)
                n += k
            else:
                n0 = E.count
                E.product(ds, *parts)
                n += E.count - n0
        print('%-22s %12d' % (label, n), file=sys.stderr)


def gen(count_only=False):
    c = Ctx()
    w = sys.stdout.write
    if count_only:
        emit_rules(c)
    else:
        from common import Emit
        E = Emit()
        emit_rules(c, E)
        E.close()
    n = 0
    for pres, words in state_blocks(c):  # S1/S2: full "Layer/Name" state names (prefixes end in '/' or are empty)
        n += len(pres) * len(words)
        if not count_only:
            words = list(ordered(words))
            for p in ordered(pres):
                w(''.join(p + v + '\n' for v in words))
    print('%-22s %12d' % (STATE_LABEL, n), file=sys.stderr)


def gen_batch(path):
    """The same candidates as `gen`, as products for `namehash batch` (folders x the parts of each rule block) instead
    of ~4e9 text lines. Format (common.Emit): one alternative per line, a line 0x01 ends a part, a line 0x02 ends a
    product. The large grammars (R4, R7, R27-R30) write their pieces as separate parts: the file is the sum of the part
    lengths, not their product (27.5 GB per round when those rules wrote every full name)."""
    from common import Emit
    c = Ctx()
    E = Emit(path)
    emit_rules(c, E)
    # S1/S2 state names: the targets hold every SM state hash (mine_strings.targets
    # reads context/animations/sm_state_targets.tsv), so a clip named this round resolves its own state next round
    # and R2/R3/R10/R13/B5 can use it. Part 1 = layer prefixes as they are (end in '/', or '' = <empty>).
    n0 = E.count
    for pres, words in state_blocks(c):
        E.product(list(ordered(pres)), [v for v in ordered(words) if v])
    print('%-22s %12d' % (STATE_LABEL, E.count - n0), file=sys.stderr)
    E.close()


# ---------------------------------------------------------------- state names
def case_variants(w):
    t = w.split('_')
    return {w, w.lower(), '_'.join(x.capitalize() for x in t), w.capitalize(), w.upper()}


STATE_LABEL = 'S1/S2 state names'


def gen_states(count_only=False):
    """`gen-states`: the S1/S2 candidates of state_blocks() as text lines (they are also part of gen and gen-batch)."""
    c = Ctx()
    w = sys.stdout.write
    total = 0
    for pres, words in state_blocks(c):
        total += len(pres) * len(words)
        if not count_only:
            w(''.join(p + x + '\n' for p in pres for x in words))
    print('states candidates', total, file=sys.stderr)


def state_blocks(c):
    """Yields (prefixes, names) products of full state names.
    S1: "Layer/Name" candidates for every SM state hash. Prefixes = the layer paths seen in that SM (and the
    global top 60); names = case variants of base names of the state's own animations (with/without trailing digits,
    the folder name) and of the SM's resolved-state tails / animation base names.
    S2: case variants of the events that transition into an unresolved state, x every prefix of the SM."""
    gpre = collections.Counter()
    for o in c.sms:
        for l in o['layers']:
            for s in l:
                sn = c.D.get(s['name'])
                if sn and '/' in sn:
                    gpre[sn.rsplit('/', 1)[0] + '/'] += 1
    GP = [p for p, _ in gpre.most_common(60)] + ['']
    for i, o in enumerate(c.sms):
        if all(s['name'] in c.D for l in o['layers'] for s in l):
            continue  # every state resolved: nothing to aim at
        pres = set(GP)
        vocab = set()
        for l in o['layers']:
            for s in l:
                sn = c.D.get(s['name'])
                if sn:
                    if '/' in sn:
                        pres.add(sn.rsplit('/', 1)[0] + '/')
                    vocab.add(sn.rsplit('/', 1)[-1])
        vocab |= c.sm_names(i)
        for l in o['layers']:
            for s in l:
                if s['name'] in c.D:
                    continue
                own = set()
                for a in s['anims']:
                    if a in c.nh:
                        n = c.nh[a]
                        x = b(n)
                        own |= {x, re.sub(r'_?\d+$', '', x), b(d(n))}
                        own |= {re.sub(r'_(fwd|bwd|back|left|right|lft|rgt|front)$', '', x)}
                own.discard('')
                words = set()
                for x in own:
                    words |= case_variants(x)
                if words:
                    yield pres, words
        # SM vocabulary for every layer prefix (states without named animations)
        words = set()
        for x in vocab:
            words |= case_variants(x)
        words.discard('')
        if words:
            yield pres, words
    # S2: the events that transition INTO a state (34% of resolved states are named like one of them:
    # aim_high -> Aim/Stand/Aim_High), with _done/_end and action_/to_ affixes stripped, x every prefix of the SM.
    load_events(c)
    for i, o in enumerate(c.sms):
        pres = set(GP)
        for sn in c.state_names(i):
            ps = sn.split('/')
            pres |= {'/'.join(ps[:k]) + '/' for k in range(1, len(ps))}
        for l in o['layers']:
            for s in l:
                if s['name'] in c.D or s['name'] not in c.inc:
                    continue
                words = set()
                for e in c.inc[s['name']]:
                    fs = {e}
                    for sf in ('_done', '_end', '_start', '_begin', '_enter', '_exit'):
                        if e.endswith(sf):
                            fs.add(e[:-len(sf)])
                    for pf in ('action_', 'to_', 'go_', 'enter_', 'play_'):
                        if e.startswith(pf):
                            fs.add(e[len(pf):])
                    for f in fs:
                        words |= case_variants(f) | {'_'.join(x.upper() if len(x) <= 3 else x.capitalize() for x in f.split('_'))}
                words.discard('')
                if words:
                    yield pres, words


def gen_events():
    """E1: thin32 event-name candidates for `hashprobe.exe targets.tsv -thin`: <verb>_<object><suffix>,
    verbs = first tokens of the avatar SM's resolved events (draw, holster, reload, emote, hit, ...), objects = tails of
    resolved events, fac_helldivers path components (with and without '_'), resolved state tails. 13.5M candidates,
    270 hits on build 26568081 where ~7 are expected by chance. Thin hits can be chance matches: keep them out of the
    dictionary; put them in context/animations/events_extra.tsv (load_events reads it), so R10/S2 confirm them with
    64-bit hits (walk_attack_exit, draw_shouldermounted, cycle_bolt_action_rifle_simo)."""
    c = Ctx()
    load_events(c)
    av = [i for i, o in enumerate(c.sms) if o['sm'] == '4d1c334d294dfa97']
    ev = set()
    for i in av:
        ev |= c.ev.get(i, set())
    verbs = {e.split('_')[0] for e in ev}
    objs = set()
    for e in ev:
        t = e.split('_')
        for k in range(1, len(t)):
            objs |= {'_'.join(t[k:]), '_'.join(t[1:k + 1])}
    for n in c.D.values():
        if n.startswith('content/fac_helldivers/'):
            for p in n.split('/')[2:]:
                if _OK.match(p) and len(p) < 30:
                    objs |= {p, p.replace('_', '')}
    for i in range(len(c.sms)):
        objs |= {sn.lower().split('/')[-1] for sn in c.state_names(i) if _OK.match(sn.lower().split('/')[-1])}
    suf = ['', '_fast', '_onehand', '_done', '_exit', '_enter', '_loop', '_start', '_end', '_prone', '_fast_onehand',
           '_drum', '_exit_done', '_enter_done']
    w = sys.stdout.write
    for v in verbs:
        for o in objs:
            w(''.join(v + '_' + o + s + '\n' for s in suf))
    for o in objs:
        w(''.join(o + s + '\n' for s in suf))


# ---------------------------------------------------------------- big searches (namehash.exe product)
def big():
    """Writes part files under work/hd2/patterns/anim_big/ and prints the product commands.
    B1 two-token edits, per folder with >= 5 named animations: E1 = the folder's names + their one-token edits
       (alphabet: the folder's tokens + numbers 0..12 + directions). part1 = '<folder>/' + left halves of E1
       (first k tokens), part2 = right halves ('_' + remaining tokens, or empty). The product holds every name with one
       edit in each half, plus recombinations of halves of different names. One product run per folder.
    B2 avatar two-level folders: part1 = cha_avatar/animation/<A>/ (A from likely list), part2 = <B>/ (avatar state
       words), part3 = names (upperbody names + stance x dir x weapon class + state tails)."""
    c = Ctx()
    out = os.path.join(WORK, 'patterns', 'anim_big')
    os.makedirs(out, exist_ok=True)
    exe = paths.NAMEHASH
    tg = paths.TARGETS
    cmds = []
    # B1
    bydir = collections.defaultdict(set)
    for n in c.named:
        bydir[d(n)].add(b(n))
    base_alpha = {str(k) for k in range(13)} | {'%02d' % k for k in range(13)} | {
        'fwd', 'bwd', 'back', 'left', 'right', 'lft', 'rgt', 'front', 'forward', 'backward', 'up', 'down', 'enter', 'exit',
        'loop', 'idle', 'start', 'stop', 'in', 'out', 'additive', 'add', 'fast', 'slow', 'light', 'medium', 'heavy'}
    b1dir = os.path.join(out, 'b1')
    os.makedirs(b1dir, exist_ok=True)
    k1 = 0
    for dr, bs in sorted(bydir.items()):
        if len(bs) < 5 or '/weapons/' in dr:
            continue
        T = set(base_alpha)
        for x in bs:
            T |= set(x.split('_'))
        E1 = set()
        for x in bs:
            t = x.split('_')
            E1.add(tuple(t))
            for k in range(len(t)):
                for y in T:
                    E1.add(tuple(t[:k] + [y] + t[k + 1:]))
            for k in range(len(t) + 1):
                for y in T:
                    E1.add(tuple(t[:k] + [y] + t[k:]))
            for k in range(len(t)):
                if len(t) > 1:
                    E1.add(tuple(t[:k] + t[k + 1:]))
        left, right = set(), {''}
        for t in E1:
            for k in range(1, len(t) + 1):
                left.add(dr + '/' + '_'.join(t[:k]))
                if k < len(t):
                    right.add('_' + '_'.join(t[k:]))
        k1 += 1
        f1, f2 = os.path.join(b1dir, '%03d_l.txt' % k1), os.path.join(b1dir, '%03d_r.txt' % k1)
        open(f1, 'w').write('\n'.join(sorted(left)) + '\n')
        open(f2, 'w').write('\n'.join(sorted('<empty>' if x == '' else x for x in right)) + '\n')
        cmds.append(('B1 %s' % dr, len(left) * len(right),
                     [exe, 'product', tg, os.path.join(b1dir, '%03d_hits.tsv' % k1), '8', f1, f2]))
    # B2
    i = [k for k in range(len(c.sms)) if c.sm_name(k) == 'content/fac_helldivers/cha_avatar/avatar_helldiver'][0]
    W = {x for x in c.words(i) if '/' not in x and len(x) < 24} | set(EXTRA)
    A = ['upperbody', 'base', 'locomotion', 'movement', 'actions', 'action', 'hit_react', 'hit_reacts', 'death', 'deaths',
         'downed', 'prone', 'swimming', 'bridge', 'override', 'overrides', 'stand', 'standing', 'crouch', 'aim', 'additive',
         'stagger', 'fullbody', 'lowerbody', 'misc', 'interactions', 'emotes', 'stratagem', 'stratagems', 'vehicles', 'mech']
    stance = ['walk', 'jog', 'run', 'sprint', 'crouch', 'prone', 'crawl', 'idle', 'stand', 'standing', 'strafe', 'turn',
              'start', 'stop', 'land', 'jump', 'fall', 'roll', 'dive', 'swim', 'downed', 'bridge', 'aim', 'move', 'enter', 'exit']
    dirs = ['', 'fwd', 'back', 'bwd', 'left', 'right', 'lft', 'rgt', 'forward', 'backward', 'fwd_left', 'fwd_right',
            'back_left', 'back_right', 'left_90', 'right_90', 'left_180', 'right_180']
    wc = {''}
    for n in c.named:
        if '/upperbody/' in n:
            wc |= {b(n)}
            wc |= set(b(n).split('_'))
    names = set(numvars({b(n) for n in c.named if '/cha_avatar/' in n or '/fp_cha_avatar/' in n}, 4))
    for s in stance:
        for dd in dirs:
            core = s + ('_' + dd if dd else '')
            names |= {core, core + '_01', core + '_02'}
            if dd:
                names.add(dd + '_' + s)
    for sn in c.state_names(i):
        names |= {x for x in bases(sn)}
    # weapon-class suffix as a 4th part
    g1, g2, g3, g4 = (os.path.join(out, 'b2_%d.txt' % k) for k in (1, 2, 3, 4))
    open(g1, 'w').write('\n'.join('content/fac_helldivers/cha_avatar/animation/' + a + '/' for a in A) + '\n')
    open(g2, 'w').write('\n'.join(sorted(x + '/' for x in W)) + '\n')
    open(g3, 'w').write('\n'.join(sorted(names)) + '\n')
    wcs = sorted({'<empty>'} | {'_' + x for x in wc if x and len(x) > 1})
    open(g4, 'w').write('\n'.join(wcs) + '\n')
    cmds.append(('B2 avatar 2-level (names)', len(A) * len(W) * len(names), [exe, 'product', tg, os.path.join(out, 'b2a_hits.tsv'), '8', g1, g2, g3]))
    cmds.append(('B2 avatar 2-level (names x weapon class)', len(A) * len(W) * len(names) * len(wcs), [exe, 'product', tg, os.path.join(out, 'b2b_hits.tsv'), '8', g1, g2, g3, g4]))
    g5 = os.path.join(out, 'b2_1all.txt')  # A from every avatar word (B2c)
    open(g5, 'w').write('\n'.join(sorted('content/fac_helldivers/cha_avatar/animation/' + x + '/' for x in W)) + '\n')
    cmds.append(('B2c avatar 2-level, A from all words', len(W) * len(W) * len(names), [exe, 'product', tg, os.path.join(out, 'b2c_hits.tsv'), '8', g5, g2, g3]))
    cmds.append(('B2d avatar 2-level, A from all words, x weapon class', len(W) * len(W) * len(names) * len(wcs), [exe, 'product', tg, os.path.join(out, 'b2d_hits.tsv'), '8', g5, g2, g3, g4]))
    # B3: avatar upperbody/<w>/ and weapons/<w>/ with w = every path component and '_' token of the
    # dictionary (~67k) x the upper-body grammar (~14k): ~0.9G each, seconds. Found upperbody/{aim_hip,aim_high,
    # objective,admin}/, weapons/{lever_action_rifle,triple_barrel_shotgun}/.
    words = set()
    for n in list(c.D.values()):
        for p in n.lower().split('/'):
            if not _OK.match(p):
                continue
            if len(p) <= 24:
                words.add(p)
            words |= {t for t in p.split('_') if 2 <= len(t) <= 16 and not t.isdigit()}
    words = {x for x in words if not re.fullmatch(r'[0-9a-f]{8,}', x)}
    ubn = sorted(upperbody_names(c))
    g6 = os.path.join(out, 'b3_names.txt')
    open(g6, 'w').write('\n'.join(ubn) + '\n')
    for tag, sub in (('up', 'upperbody/'), ('wp', 'weapons/'), ('root', '')):
        g = os.path.join(out, 'b3_%s.txt' % tag)
        open(g, 'w').write('\n'.join(sorted(AV + sub + x + '/' for x in words)) + '\n')
        cmds.append(('B3 avatar %s<token>/ x upper-body grammar' % sub, len(words) * len(ubn),
                     [exe, 'product', tg, os.path.join(out, 'b3_%s_hits.tsv' % tag), '8', g, g6]))
    # B4: token triples per SM family: dirs = named dirs + <named group dir>/<token>/, names =
    # <t1>[_<t2>][_<t3>]<suffix>. SEAF (1,065 dirs x 152 tokens: ~100G, 9 min) found seaf/crouch/, seaf/vehicles/frv/,
    # idle_react_helldiver_NN; bridge crew (83 dirs, 2.9G) found cheer/, robotics/, admiral/.
    sfx = os.path.join(out, 'b4_suf.txt')
    open(sfx, 'w').write('\n'.join(['<empty>'] + TP_SUF[1:] + ['_female', '_01_female', '_1_female', '_loop_female',
                                                                '_enter_female', '_exit_female']) + '\n')
    fams = collections.defaultdict(set)
    for i in c.tsm:
        if sum(1 for a in c.sm2a[i] if a in c.unn) >= 3:  # 3 and up: 22 more small families than >= 20, ~1e12 candidates in all
            for r in c.roots(i):
                fams[r].add(i)
    for r, idx in sorted(fams.items()):
        named_dirs = {d(n) for n in c.named if n.startswith(r + '/')}
        if not named_dirs:
            continue
        tok = set()
        for i in idx:
            tok |= set(token_set(c, i))
        groups = {x for x in named_dirs if x != r}
        ds = set(x + '/' for x in named_dirs) | {g + '/' + t + '/' for g in groups | {r} for t in tok}
        tag = re.sub(r'[^a-z0-9]+', '_', r.split('content/')[-1])[-60:]
        g1, g2, g3 = (os.path.join(out, 'b4_%s_%s.txt' % (tag, k)) for k in ('dirs', 't1', 't2'))
        open(g1, 'w').write('\n'.join(sorted(ds)) + '\n')
        open(g2, 'w').write('\n'.join(sorted(tok | {'generic_' + t for t in tok})) + '\n')
        open(g3, 'w').write('<empty>\n' + '\n'.join('_' + t for t in sorted(tok)) + '\n')
        cmds.append(('B4 token triples %s' % r, len(ds) * 2 * len(tok) * (len(tok) + 1) ** 2 * (len(TP_SUF) + 6),
                     [exe, 'product', tg, os.path.join(out, 'b4_%s_hits.tsv' % tag), '8', g1, g2, g3, g3, sfx]))
    # B5-B7: see hand_rule_parts()
    for label, parts in hand_rule_parts(c):
        files = []
        for k, lines in enumerate(parts):
            files.append(os.path.join(out, '%s_p%d.txt' % (label.split()[0].lower(), k + 1)))
            _write_part(files[-1], lines)
        n = 1
        for p in parts:
            n *= len(p)
        cmds.append((label, n, [exe, 'product', tg, os.path.join(out, '%s_hits.tsv' % label.split()[0].lower()), '8']
                     + files))
    for label, n, cmd in cmds:
        print('# %s: %.3g candidates' % (label, n))
        print(' '.join('"%s"' % x if ' ' in x else x for x in cmd))


# ---------------------------------------------------------------- B5-B7: hand-written shapes as product jobs
# gpuloop re-runs them after every merge, and only the lines that are new since the last complete run cost GPU work.
# Where a gpusolve search of these shapes solves the tail (any 1-8 bytes), the tail is a word list here: gpuloop runs
# gpuprod products only, and every gpusolve hit of these shapes ended in a dictionary word or a number.
HR_AFF = ['', 'add_', 'offset_', 'action_', 'actions_', 'anim_', 'base_', 'additive_', 'state_', 'idle_', 'combat_',
          'passive_', 'pose_', 'loop_', 'generic_', 'cha_']
HR_SUF = ([''] + ['_%d' % k for k in range(13)] + ['_%02d' % k for k in range(13)] + [str(k) for k in range(10)] +
          ['_loop', '_var_1', '_var_2', '_a', '_b', '_idle', '_enter', '_exit', '_start', '_end', '_left', '_right',
           '_l', '_r'])
HR_WSUF = ['', '_01', '_02', '_03', '_1', '_2', '_loop', '_idle', '_left', '_right', '_back', '_fwd', '_start', '_end']
GRID_MID = 2000    # B6: top anim tokens (then as many top index tokens) allowed as the one new token before the
                   # ending. Hold-out: 4500 -> 36 + 54 names in rounds 1/2 (9e11), 2000 -> 36 + 52 (4e11)


def _write_part(path, lines):
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        for x in ordered(lines):
            f.write((x or '<empty>') + '\n')


def leaf_token_counts(c):
    if not hasattr(c, '_ltok'):
        c._ltok = collections.Counter()
        for n in c.D.values():
            c._ltok.update(n.rsplit('/', 1)[-1].lower().split('_'))
    return c._ltok


def hr_words(c):
    """The word list of the B jobs: google10k words + every alphabetic leaf token used by >= 2 known names.
    work/hd2/wordlists/google10k.txt is optional: scripts/fetch_wordlists.py does not fetch it (put a copy of the
    google-10000-english list there); without it only the index tokens are used."""
    tok = leaf_token_counts(c)
    w = {t for t, k in tok.items() if k >= 2 and re.fullmatch(r'[a-z]+', t)}
    fn = os.path.join(WORK, 'wordlists', 'google10k.txt')
    if os.path.exists(fn):
        w |= {x.strip().lower() for x in open(fn, encoding='utf-8', errors='replace') if x.strip().isalpha()}
    return sorted(w)


def _state_tokens(sn):
    toks = []
    for p in sn.lower().split('/'):
        if p in ('group_state', 'group_state_1'):
            continue
        for t in p.split('_'):
            if t and t not in toks and not t.isdigit():
                toks.append(t)
    return toks


def b5_prefix_reorder(c):
    """B5: <folder>/<prefix word><1-4 state tokens in any order><suffix>.
    folder = every named animation folder + every SM's ancestors x /animation(s) (global: warrior_big holds warrior's
    clips); state tokens = the distinct '_' tokens of a resolved state path of an SM with unnamed clips (group_state
    dropped, first 7), every ordered selection of 1-4, 1-3 also with each token's singular/plural form. Examples:
    cha_warrior/animations/actions/add_taunts_minor_1, cha_strider/animations/combat_additives3,
    cha_bodyhorror_bladed/animations/action/action_target_aquired2. ~1e11 candidates (one second of GPU)."""
    fold = {d(n) for n in c.named}
    for i in range(len(c.sms)):
        sn = c.sm_name(i)
        if sn:
            ps = sn.split('/')
            for k in range(2, len(ps)):
                fold |= {'/'.join(ps[:k]) + '/animation', '/'.join(ps[:k]) + '/animations'}
    perms = set()
    for i in c.tsm:
        for sn in c.state_names(i):
            toks = _state_tokens(sn)[:7]
            for r in range(1, min(4, len(toks)) + 1):
                for pm in itertools.permutations(toks, r):
                    perms.add('_'.join(pm))
                    if r <= 3:
                        for vv in itertools.product(*[sorted({t, t[:-1] if t.endswith('s') and len(t) > 3 else t + 's'})
                                                      for t in pm]):
                            perms.add('_'.join(vv))
    perms = sorted(p for p in perms if _OK.match(p))
    return [sorted(f + '/' + a for f in fold for a in HR_AFF), perms, HR_SUF]


def _sm_heads(c, i):
    """Token-boundary prefixes of the SM's named clips, with their folder: '<dir>/', '<dir>/<t1>_', ...,
    '<dir>/<full leaf>_'."""
    out = set()
    for a in c.sm2a[i]:
        if a in c.nh:
            dr, leaf = c.nh[a].rsplit('/', 1)
            t = leaf.split('_')
            for k in range(len(t) + 1):
                out.add(dr + '/' + ''.join(x + '_' for x in t[:k]))
    return out


def anim_tokens(c):
    tok = collections.Counter()
    for n in c.named:
        tok.update(set(b(n).split('_')))
    return tok


def b6_grid_cell(c, words):
    """B6, the grid-cell solve as a product:
    <token-boundary prefix of a named clip of an SM that still has unnamed clips> x {'', <one of GRID_MID tokens>_,
    0_..9_, 0mps_..30mps_} x <ending>. A gpusolve search solves the ending (1-8 bytes); here it is a word list: every
    animation token, the hr_words words, numbers 0-99 / 00-99 and 0mps..30mps. Every gpusolve hit of the shape is in it (walk_2mps_fwd_turn_lft_30_alt_1
    = walk_2mps_fwd_turn_lft_30_ + alt_ + 1, helmsman_seated_work_ + 11_ + long, glide_loop_3_ + climb45).
    The grid around each hit is filled on the CPU by R19 (family grid) in the next round's gen stream."""
    heads = set()
    for i in c.tsm:
        heads |= _sm_heads(c, i)
    tok = anim_tokens(c)
    allt = collections.Counter()
    for n in c.D.values():
        allt.update(sorted(set(n.rsplit('/', 1)[-1].lower().split('_'))))   # sorted: ties below keep first-seen order
    mid = [t for t, _ in most_common(tok) if re.fullmatch(r'[a-z0-9]+', t)][:GRID_MID]
    seen = set(mid)
    for t, _ in allt.most_common():
        if len(mid) >= 2 * GRID_MID:
            break
        if t not in seen and re.fullmatch(r'[a-z0-9]+', t):
            mid.append(t)
            seen.add(t)
    mids = [''] + sorted({t + '_' for t in mid} | {'%d_' % k for k in range(10)} | {'%dmps_' % k for k in range(31)})
    ends = {t for t in tok if re.fullmatch(r'[a-z0-9]+', t)} | set(words)
    ends |= {str(k) for k in range(100)} | {'%02d' % k for k in range(100)} | {'%dmps' % k for k in range(31)}
    return [sorted(heads), mids, sorted(ends)]


GRID_NUMS = [str(k) for k in range(13)] + ['%02d' % k for k in range(13)] + ['15', '30', '45', '60', '90', '135', '180']


def _grid_heads_words(c, words):
    heads = set()
    for i in c.tsm:
        heads |= _sm_heads(c, i)
    tok = anim_tokens(c)
    w = {t for t in tok if re.fullmatch(r'[a-z0-9]+', t)} | set(words)
    w |= {str(k) for k in range(100)} | {'%02d' % k for k in range(100)} | {'%dmps' % k for k in range(31)}
    top = [t for t, _ in most_common(tok) if re.fullmatch(r'[a-z0-9]+', t) and not t.isdigit()][:20]
    mids = [''] + [t + '_' for t in top] + ['%d_' % k for k in range(10)]
    return heads, tok, w, mids


def b6b_grid_short(c, words):
    """B6b: the solved B6 endings that are two pieces (walk_2mps_bck_ + turn_ + lft_30; ... + alt_ + 1;
    dragon glide_loop_ + 3_ + climb45): <prefix> x {'', top-20 anim token_, 0_..9_} x {<short anim token>_<number>,
    <number>_<short anim token>, <word><number>}. Small: the middle is the top 20 only."""
    heads, tok, w, mids = _grid_heads_words(c, words)
    short = [t for t in tok if re.fullmatch(r'[a-z]{1,5}', t)]
    ends = {a + '_' + n for a in short for n in GRID_NUMS} | {n + '_' + a for a in short for n in GRID_NUMS}
    ends |= {x + n for x in w if x.isalpha() for n in GRID_NUMS}
    return [sorted(heads), mids, sorted(ends)]


def b6m_grid_middle(c, words):
    """B6m, the middle-solve form of B6: <token-boundary prefix of a named clip> x <one word> x
    <an ending of the SM's named clips> ('_' + their last 1..all tokens, SM-local endings pooled over the SMs with
    unnamed clips). walk_hostile_ + 4mps + _turn_left_45, colony_relay_crank_ + twist + _left, combat_crawl_back_1_turn_
    + l + _180. The global tails of tokenedit (2+ uses, <= 3 tokens) miss most of these."""
    heads, tok, w, mids = _grid_heads_words(c, words)
    tails = {''}
    for i in c.tsm:
        for x in c.sm_names(i):
            t = x.split('_')
            tails |= {'_' + '_'.join(t[k:]) for k in range(1, len(t))}
    return [sorted(heads), sorted(w), sorted(tails)]


def b6n_grid_middle_tok(c, words):
    """B6n: <prefix> x {'', top-20 anim token_, 0_..9_} x <word> x <one of the 150 most common
    endings of named animations> (walk_ + combat_ + 4mps + _bck, helmsman_seated_work_08_ + '' + long + _female)."""
    heads, tok, w, mids = _grid_heads_words(c, words)
    endc = collections.Counter()
    for n in c.named:
        t = b(n).split('_')
        endc.update({'_' + '_'.join(t[k:]) for k in range(1, len(t))})
    ends = [''] + [e for e, _ in most_common(endc, 150)]
    return [sorted(heads), mids, sorted(w), ends]


def b7_unit_words(c, words):
    """B7 ('unit-name prefix + words' / 'SM folder two-word product'): for every SM with unnamed
    clips, <folder>/[<token run of its unit name>_|anim_|add_][<word>_]<word><suffix>; folders = the SM's own dir and
    its /animation(s), and the folders of its named clips (an unnamed SM: its named clips' folders, unit = the folder
    above animation(s)). se_destroyer_weapons_extended_idle, cy_freighter_space_battle_warp, tcs/animations/
    tower_light_rotate_start, conscript tasks/work_weld_1.
    Trimmed by what gpusolve searches of the shape found: not the avatar SM (9.3e11 candidates: 0 hits; it has R4/R12/B2/B3), no
    `anim_` prefix (0 of 93 hold-out decompositions), unit token runs only for SMs with <= 60 unnamed clips (every
    unit-prefixed hit was a small prop/vehicle SM; the big SMs' hits had no prefix), the optional first word only from
    index leaf tokens used >= 5 times (the hold-out finds the same 74 names as with all 12k words): 9.1e12 -> 1.5e12."""
    lines = set()
    for i in c.tsm:
        smn = c.sm_name(i)
        if c.sms[i]['sm'] == '4d1c334d294dfa97':  # avatar_helldiver
            continue
        small = sum(1 for a in c.sm2a[i] if a in c.unn) <= 60
        dirs = c.sm_dirs(i)
        units = []
        if smn:
            dr, leaf = smn.rsplit('/', 1)
            units.append((dirs | {dr, dr + '/animation', dr + '/animations'}, leaf))
        else:
            for x in dirs:
                m = re.match(r'^(.*?)/animations?', x)
                units.append(({x}, (m.group(1) if m else x).rsplit('/', 1)[1]))
        for ds, unit in units:
            t = unit.split('_')
            pre = {'', 'add_'}
            for a in range(len(t) if small else 0):
                for z in range(a + 1, len(t) + 1):
                    x = '_'.join(t[a:z])
                    if not x.isdigit() and len(x) > 2 and x != 'cha':
                        pre.add(x + '_')
            for x in ds:
                lines |= {x + '/' + p for p in pre}
    tok = leaf_token_counts(c)
    first = [x for x in words if tok[x] >= 5]
    return [sorted(lines), [''] + [x + '_' for x in first], [x + s for x in words for s in HR_WSUF]]


B8_NUM = ['_01', '_02', '_03', '_1', '_2']
B9_END = ['', '_01', '_02', '_03', '_1', '_2']


def b8_tasks_dictionary(c):
    """B8: the tasks grammar with the verb from the dictionary: <unit>/animation[s]/tasks/
    {task_,''}<word>_<NN><phase>, word = words_alpha + the hr_words words, for every unit with unnamed clips (R21's
    folders). task_scavenge_01_enter came from a vocabulary-free solve; this finds such a verb itself (~4e9)."""
    words = set(hr_words(c))
    fn = os.path.join(WORK, 'wordlists', 'words_alpha.txt')
    if os.path.exists(fn):
        words |= {x.strip().lower() for x in open(fn, encoding='utf-8', errors='replace')
                  if x.strip().isalpha() and x.strip().isascii() and len(x.strip()) >= 3}
    ds = sorted(x + '/' + p for x in task_dirs(c) for p in ('task_', ''))
    return [ds, sorted(words), [n + p for n in B8_NUM for p in TASK_PH]]


def b9_verb_two_words(c, words):
    """B9 (attack_car_flip_01 beside attack_both_arms_02, attack_stationary_spin_01,
    attack_moving_combo_01): <folder>/<verb>_<word>_<word><number> where <verb>_ is the first token of >= 2 named
    clips of >= 3 tokens in a folder of an SM with unnamed clips, words = hr_words (google10k + index leaf
    tokens used >= 2 times), number '', _01.._03, _1, _2."""
    heads = set()
    for i in c.tsm:
        if c.sms[i]['sm'] == '4d1c334d294dfa97':  # avatar: its own grammar rules
            continue
        cnt = collections.Counter()
        for a in c.sm2a[i]:
            if a in c.nh:
                dr, leaf = c.nh[a].rsplit('/', 1)
                t = leaf.split('_')
                if len(t) >= 3 and t[0].isalpha():
                    cnt[dr + '/' + t[0] + '_'] += 1
        heads |= {h for h, k in cnt.items() if k >= 2}
    return [sorted(heads), [w + '_' for w in words], list(words), B9_END]


def hand_rule_parts(c):
    """Yields (label, [part lists]) for B5-B9, one job at a time (each job's lists are < 0.5M strings; the caller
    writes them before the next job is built)."""
    words = hr_words(c)
    yield 'B5 prefix word + state token reorder', b5_prefix_reorder(c)
    yield 'B6 grid cell (prefix x token x ending)', b6_grid_cell(c, words)
    yield 'B6b grid cell, two-piece endings', b6b_grid_short(c, words)
    yield 'B6m grid cell middle (prefix x word x SM ending)', b6m_grid_middle(c, words)
    yield 'B6n grid cell middle (prefix x top token x word x common ending)', b6n_grid_middle_tok(c, words)
    yield 'B7 unit token run + 1-2 words', b7_unit_words(c, words)
    yield 'B8 tasks grammar x dictionary verb', b8_tasks_dictionary(c)
    yield 'B9 verb + two words + number', b9_verb_two_words(c, words)


def _slot_pairs(names, pre=''):
    """(left, right) around one '_'-token slot of each name: substitution of each token and insertion at each place."""
    P = set()
    for n in names:
        t = n.split('_')
        for k in range(len(t)):
            P.add((pre + '_'.join(t[:k]) + ('_' if k else ''), ('_' if k < len(t) - 1 else '') + '_'.join(t[k + 1:])))
        for k in range(len(t) + 1):
            P.add((pre + '_'.join(t[:k]) + ('_' if k else ''), ('_' if k < len(t) else '') + '_'.join(t[k:])))
    return P


def slots(nv=6000):
    """One-slot edits with a GLOBAL vocabulary (the nv most frequent tokens of every known name): L + word + R for
    every pair L\\tR. Writes CTX/slots_{files,states,events}.tsv (the pairs) + slots_V{l,c}.txt, and for files and
    states CTX/slots_<k>.batch: the pairs grouped as products [Ls] x words x [Rs] (the Ls that share one set of Rs),
    with a `namehash batch` command (and the gpuq + `gpuprod -batch` form) for each. The events job checks thin32
    hashes, and no tool here runs a batch file against thin32 targets (namehash batch and gpuprod -batch are 64-bit,
    gputhin takes one product per run): its pairs are written, but no command is printed.
      files   SM named folders x one-token edit of the SM's named basenames / state tails / events (0.95M pairs x 6k =
              5.7G; 97 new on its first run: new weapon classes bullpup, plasmagun, pistol_angled, c4, detonator in
              avatar upperbody/*; corrupted stagger_massive_*; seaf weapons/eat_*). With wide folders: 4.1M pairs, +15.
      states  one-token edits (in '/' and '_' positions) of the SM's resolved state names and of its events under its
              state prefixes; vocabulary lower + Capitalized (5.7G; 98 new: Ragdoll_States/Death_Chest/Death_Sequence_3,
              Wield_Shouldermounted/Staggers/*, BASE/Drop/cutscene_drop_01, Group_State/Upperbody_Angry).
      events  (-thin) one-token edits of every event, state tail and file basename -> 32-bit event hits. Chance hits
              are common (~300 per run): confirm them with 64-bit names before merging (an event is the file name in 13%
              of named single states, ~100% in cutscene SMs; the state tail in 34%). The 64-bit
              candidates that confirm them: SM wide folders x event x suffixes, SM state prefixes x case variants."""
    c = Ctx()
    load_events(c)
    tok = collections.Counter()
    for fn in NAMES:
        for line in open(fn, encoding='utf-8', errors='replace'):
            p = line.rstrip('\n').split('\t')
            if len(p) >= 3:
                tok.update(x for x in re.split(r'[/_.:\s]+', p[2].lower()) if re.fullmatch(r'[a-z][a-z0-9]*', x))
    V = [t for t, _ in tok.most_common(nv)]
    open(os.path.join(CTX, 'slots_Vl.txt'), 'w').write('\n'.join(V) + '\n')
    Vc = sorted(set(V) | {v.capitalize() for v in V})
    open(os.path.join(CTX, 'slots_Vc.txt'), 'w').write('\n'.join(Vc) + '\n')
    PF, PS, PE = set(), set(), set()
    for i in c.tsm:
        names = set(c.sm_names(i)) | {sn.rsplit('/', 1)[-1].lower() for sn in c.state_names(i)} | {e.lower() for e in c.ev.get(i, ())}
        for d_ in c.sm_dirs(i):
            PF |= _slot_pairs(names, d_ + '/')
        sts = set(c.state_names(i))
        pres = {sn.rsplit('/', 1)[0] + '/' for sn in sts if '/' in sn} | {''}
        for e in c.ev.get(i, ()):
            sts |= {p + v for p in pres for v in (e, e.capitalize(), '_'.join(t.capitalize() for t in e.split('_')))}
        for sn in sts:
            parts = re.split(r'([/_])', sn)
            for k in range(0, len(parts), 2):
                PS.add((''.join(parts[:k]), ''.join(parts[k + 1:])))
            for k in range(1, len(parts), 2):
                PS.add((''.join(parts[:k + 1]), parts[k] + ''.join(parts[k + 1:])))
    E = set()
    for i in range(len(c.sms)):
        E |= {e.lower() for e in c.ev[i]} | {sn.rsplit('/', 1)[-1].lower() for sn in c.state_names(i)}
    E |= {b(n) for n in c.named}
    PE = _slot_pairs({e for e in E if re.fullmatch(r'[a-z0-9_]+', e)})
    from common import Emit
    for k, P, words in (('files', PF, V), ('states', PS, Vc), ('events', PE, V)):
        fn = os.path.join(CTX, 'slots_%s.tsv' % k)
        open(fn, 'w').write(''.join('%s\t%s\n' % p for p in sorted(P)))
        print('# %s: %d pairs x %d words' % (k, len(P), len(words)))
        if k == 'events':  # thin32: namehash batch and gpuprod -batch check 64-bit targets only
            print('# events: not run here (no thin32 batch tool in this repo); pairs in %s' % fn)
            continue
        # L + word + R for every pair = one product [Ls] x words x [Rs] per group of Ls with the same set of Rs
        # (exact: no candidate outside the pairs; ~2-3k products)
        byl = collections.defaultdict(set)
        for l_, r_ in P:
            byl[l_].add(r_)
        groups = collections.defaultdict(list)
        for l_, rs in byl.items():
            groups[frozenset(rs)].append(l_)
        bf = os.path.join(CTX, 'slots_%s.batch' % k)
        E = Emit(bf)
        for rs, ls in sorted(groups.items(), key=lambda g: sorted(g[1])):
            E.product(sorted(ls), words, sorted(rs))
        E.close()
        hits = os.path.join(CTX, 'slots_%s_hits.tsv' % k)
        print('"%s" batch "%s" "%s" 8 "%s"' % (paths.NAMEHASH, paths.TARGETS, hits, bf))
        print('# or on the GPU: "%s" -max-min 15 "%s" -batch "%s" "%s" "%s"' % (paths.GPUQ, paths.GPUPROD, paths.TARGETS,
                                                                            hits, bf))


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'gen'
    if cmd == 'slots':
        slots()
        sys.exit()
    if cmd == 'extract':
        extract()
    elif cmd == 'gen':
        gen()
    elif cmd == 'gen-batch':
        gen_batch(sys.argv[2])
    elif cmd == 'stats':
        gen(True)  # includes S1/S2
    elif cmd == 'gen-states':
        gen_states()
    elif cmd == 'big':
        big()
    elif cmd == 'gen-events':
        gen_events()
    else:
        sys.exit(__doc__)
