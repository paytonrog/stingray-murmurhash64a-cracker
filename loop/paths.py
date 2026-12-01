"""Every location the tools use, for the selected game. One place to change.

Choosing the game (first that is set):
  --game <id>            on any script's command line (removed from sys.argv here, so scripts don't have to parse it)
  STINGRAY_GAME=<id>     environment (this module sets it, so child processes use the same game)
  "game": "<id>"         in config.local.json
  hd2                    the default

A game is a folder games/<id>/ with a game.json (see docs/GAMES.md). Per-game settings of your machine go in
config.local.json (optional, gitignored), under the game's id:

  {"game": "hd2",
   "hd2":      {"install": "<Steam library>/steamapps/common/Helldivers 2",
                "decrypted_dll": "<path to a readable game.dll image>"},        # optional: enables the game.dll rules
   "darktide": {"install": "<Steam library>/steamapps/common/Warhammer 40,000 DARKTIDE",
                "hash_dump": "<path to hashes.bin>"}}                           # written by limn --dump-hashes

Top-level "install" / "decrypted_dll" keys (an older layout) are ignored with a warning on stderr.

Environment:
  STINGRAY_CONFIG=<file>   read this instead of config.local.json
  CRACKER_BIN=<dir>       where the built tools are (default bin/, written by build.sh)
  GPUQ_DIR=<dir>           gpuq's queue folder (default: CRACKER_BIN); gpu_lock_dir() follows it

Layout:
  tools/                   sources of the crackers (any Stingray game); build.sh builds them into bin/
  loop/                    the engine: rule loop, incremental string step, sibling solve, merge (any game)
  scripts/                 helpers: verify, export, review-file reading queue, ...
  games/<id>/game.json     the game's settings
  games/<id>/names/        index.tsv = the recovered names (kind, hash, name, source); rejected.tsv = chance matches
  games/<id>/rules/        the game's rule modules (run by loop/gpuloop.py)
  games/<id>/areas/        the search board: one file per area
  games/<id>/data/         game data shipped with the repo, if any (hd2: the data-library tables)
  work/<id>/               everything generated (gitignored):
    public/name-hashes.tsv   the community's public lists (scripts/fetch_public_names.py)
    snapshot/                resource list (resources.tsv.gz), and whatever else the game's extract step writes
    targets.tsv, strings.txt, dirs.txt ...   built by mine_strings.py
    context/, patterns/, gpuloop/, state/    rule modules' and the loop's working files
"""
import json
import os
import sys

LOOP = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(LOOP)
GAMES = os.path.join(ROOT, 'games')

CONFIG = os.environ.get('STINGRAY_CONFIG') or os.path.join(ROOT, 'config.local.json')
_cfg = {}
try:
    _cfg = json.load(open(CONFIG, encoding='utf-8'))
except (OSError, ValueError):
    pass
if not isinstance(_cfg, dict):
    _cfg = {}
# machine settings of a game belong under its id; top-level ones (an older layout) are ignored: say so, once per
# process tree (child processes inherit the flag)
_old = [k for k in ('install', 'decrypted_dll') if k in _cfg]
if _old and not os.environ.get('STINGRAY_CONFIG_WARNED'):
    os.environ['STINGRAY_CONFIG_WARNED'] = '1'
    print('warning: %s: top-level %s ignored; put %s under the game\'s id, e.g. {"hd2": {"%s": ...}}'
          % (os.path.basename(CONFIG), ', '.join(repr(k) for k in _old), 'it' if len(_old) == 1 else 'them', _old[0]),
          file=sys.stderr)


def _pick_game():
    for i, a in enumerate(sys.argv):
        if a == '--game' and i + 1 < len(sys.argv):
            g = sys.argv[i + 1]
            del sys.argv[i:i + 2]
            return g
        if a.startswith('--game='):
            del sys.argv[i]
            return a.split('=', 1)[1]
    return os.environ.get('STINGRAY_GAME') or _cfg.get('game') or 'hd2'


GAME = _pick_game()
GAME_DIR = os.path.join(GAMES, GAME)
if not os.path.isfile(os.path.join(GAME_DIR, 'game.json')):
    sys.exit('unknown game %r: no %s (games: %s)' % (GAME, os.path.join('games', GAME, 'game.json'), ', '.join(
        sorted(d for d in os.listdir(GAMES) if os.path.isfile(os.path.join(GAMES, d, 'game.json'))))))
os.environ['STINGRAY_GAME'] = GAME
INFO = json.load(open(os.path.join(GAME_DIR, 'game.json'), encoding='utf-8'))
# machine settings: config.local.json["<game>"]
LOCAL = dict(_cfg.get(GAME) or {})

RULES = os.path.join(GAME_DIR, 'rules')
for _p in (LOOP, GAME_DIR, RULES):      # so `import mine_strings`, `import datalib_decode`, `import common` work anywhere
    if _p not in sys.path:
        sys.path.append(_p)

BIN = os.environ.get('CRACKER_BIN') or os.path.join(ROOT, 'bin')   # build.sh output
NAMEHASH = os.path.join(BIN, 'namehash.exe')
HASHPROBE = os.path.join(BIN, 'hashprobe.exe')
GPUQ = os.path.join(BIN, 'gpuq.exe')
GPUPROD = os.path.join(BIN, 'gpuprod.exe')
GPUSOLVE = os.path.join(BIN, 'gpusolve.exe')
CPU_THREADS = max(1, (os.cpu_count() or 4) - 2)   # default worker count of the CPU tools: all cores but two


def gpu_lock_dir():
    """gpuq's lock folder, where gpuq looks for it: its queue folder is GPUQ_DIR, or the folder holding gpuq.exe.
    The lock's `owner` file names the pid of the gpuq that holds the GPU. Read at call time (tests set the env)."""
    return os.path.join(os.environ.get('GPUQ_DIR') or BIN, 'gpu.lock')


NAMES = os.path.join(GAME_DIR, 'names')
CRACKED = os.path.join(NAMES, 'index.tsv')
REJECTED = os.path.join(NAMES, 'rejected.tsv')
DL_NAMES_CRACKED = os.path.join(NAMES, 'dl-type-names.txt')
AREAS = os.path.join(GAME_DIR, 'areas')

WORK = os.path.join(ROOT, 'work', GAME)
PUBLIC = os.path.join(WORK, 'public')
PUBLIC_NAMES = os.path.join(PUBLIC, 'name-hashes.tsv')
FILEDIVER_HASHES = os.path.join(PUBLIC, 'xypwn__filediver', 'hashes')
SNAPSHOT = os.path.join(WORK, 'snapshot')
RESOURCES = os.path.join(SNAPSHOT, 'resources.tsv.gz')   # type, name, 3 x sha1 or -, 3 sizes, archives (see docs/GAMES.md)
DATALIB = os.path.join(WORK, 'datalib')
RECORD_CACHE = os.path.join(WORK, 'datalib-records', 'cache')   # hd2: games/hd2/datalib_records.py
CONTEXT = os.path.join(WORK, 'context')
PATTERNS = os.path.join(WORK, 'patterns')
TARGETS = os.path.join(WORK, 'targets.tsv')
WWISE_IDS = os.path.join(WORK, 'wwise_ids.tsv')   # Wwise ids, one per line (the game's extract); export_names reads it
UNIT_BONE_HASHES = os.path.join(WORK, 'unit_bone_hashes.txt')   # hd2: every unit's bone/node thin32, one 8-hex per line
UNIT_BONES = os.path.join(WORK, 'unit_bones.tsv')   # hd2: <unit name 16-hex> TAB <joint thin32 8-hex>, one line per unit and joint
OLD_DATALIBS = os.path.join(WORK, 'old-datalibs')   # hd2, optional: data libraries of older builds

BUILD = str(INFO.get('build', ''))
DATA_DATALIB = os.path.join(GAME_DIR, 'data', 'datalib', BUILD)

INSTALL = LOCAL.get('install') or INFO.get('install_default', '')
STEAMAPPS = os.path.abspath(os.path.join(INSTALL, '..', '..')) if INSTALL else ''
DECRYPTED_DLL = LOCAL.get('decrypted_dll') or None
if DECRYPTED_DLL and not os.path.exists(DECRYPTED_DLL):
    DECRYPTED_DLL = None


def need(path, what):
    """True if path exists; otherwise print one line saying what is skipped and return False."""
    if path and os.path.exists(path):
        return True
    print('skipped: %s (missing %s)' % (what, os.path.relpath(path, ROOT) if path else 'decrypted_dll in config.local.json'),
          file=sys.stderr)
    return False
