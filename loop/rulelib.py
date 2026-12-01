"""What every game's rule modules share: the known names, the candidate emitter, small path helpers.

A rule module is games/<id>/rules/<group>.py with any of these commands (loop/gpuloop.py runs them):

    python <group>.py extract            build the module's context tables under work/<id>/context/<group>/ (optional)
    python <group>.py gen                candidates, one per line, on stdout (the loop pipes them into hashprobe)
    python <group>.py gen-batch <file>   the same candidates as products for `namehash batch` (optional, much faster)
    python <group>.py big                write part files and print one `namehash.exe product ...` job line per
                                         product: gpuloop runs each job through gpuprod on the GPU (or through
                                         namehash on the CPU when it is small)

gpuloop runs `gen-batch` for a module that defines a top-level `gen_batch` function, and `big` for one that defines
`big` (module_has below); a thin wrapper that hands its command line to another module (generic_rules.main())
counts as having what that module has.

Start a module with:

    import os, sys
    sys.path.insert(0, <repo>/loop)   # or the bootstrap in docs/GAMES.md
    import paths
    from rulelib import Emit, load_known, murmur64, split
"""
import os
import sys

import paths
from hashlookup import murmur64  # noqa: F401

WORK = paths.WORK
CONTEXT = paths.CONTEXT
KNOWN_FILES = [paths.PUBLIC_NAMES, paths.CRACKED]


def load_known():
    """Current known names, read fresh: ({hash64 hex: name}, {thin32 hex: name})."""
    n64, n32 = {}, {}
    for f in KNOWN_FILES:
        if not os.path.exists(f):
            continue
        for line in open(f, encoding='utf-8', errors='replace'):
            if line.startswith('#'):
                continue
            p = line.rstrip('\n').split('\t')
            if len(p) < 3:
                continue
            if p[0] == 'murmur64':
                n64.setdefault(p[1], p[2])
            elif p[0] == 'thin32':
                n32.setdefault(p[1], p[2])
    return n64, n32


def module_has(path, func, _seen=None):
    """True if the rule module at `path` provides the command function `func` ('gen_batch', 'big'): it defines it at
    top level, or it passes its command line on to a module of loop/ or of the game's rules/ that has it (a call of
    <module>.main() or <module>.<func>(), `from <module> import <func>`, or `from <module> import main` and a bare
    main() call). Read from the source; nothing is
    imported or run."""
    import ast
    seen = _seen if _seen is not None else set()
    path = os.path.abspath(path)
    if path in seen:
        return False
    seen.add(path)
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            tree = ast.parse(f.read(), path)
    except (OSError, SyntaxError, ValueError):
        return False
    if any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == func for n in tree.body):
        return True

    def has(mod):
        for d in (os.path.dirname(path), paths.RULES, paths.LOOP):
            f = os.path.join(d, mod.replace('.', os.sep) + '.py')
            if os.path.isfile(f):
                return module_has(f, func, seen)
        return False

    imported = {}   # local name -> module name
    from_main = {}  # local name of a `from <module> import main` -> module name
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                imported[a.asname or a.name] = a.name
        elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
            if any(a.name == func for a in n.names) and has(n.module):
                return True
            for a in n.names:
                if a.name == 'main':
                    from_main[a.asname or a.name] = n.module
    called = {n.func.value.id for n in ast.walk(tree)
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
              and n.func.attr in ('main', func)}
    if any(has(imported[name]) for name in sorted(called & set(imported))):
        return True
    # `from <module> import main` and then a bare main() call
    bare = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    return any(has(from_main[name]) for name in sorted(bare & set(from_main)))


def type_hash(name):
    return '%016x' % murmur64(name)


def resources():
    """[(type hex, name hex)] of the game's resource list (work/<id>/snapshot/resources.tsv.gz)."""
    import gzip
    out = []
    with gzip.open(paths.RESOURCES, 'rt', encoding='utf-8') as f:
        for line in f:
            p = line.rstrip('\n').split('\t')
            if p[0] != 'type':
                out.append((p[0], p[1]))
    return out


def split(path):
    d, _, b = path.rpartition('/')
    return d, b


class Emit:
    """Where a module's `gen` rules send their candidates, so one rule body serves both modes:

        E = Emit()            # `gen`: every candidate as a text line on stdout (pipe into hashprobe)
        E = Emit(path)        # `gen-batch <path>`: products for `namehash batch` (tools/namehash/product.go)
        E.product(dirs, names)        # every concatenation of one string from each part (any number of parts)
        E.line(s) / E.lines(iterable) # single candidates that are not a product
        E.close()

    Python printing ~1-2M lines/s is the floor of a loop round; a product is written as its parts
    (len(a) + len(b) lines instead of len(a) * len(b)) and namehash multiplies and hashes it on all cores. Write a rule
    as a product wherever its loops are independent (folder x name, stem x suffix); keep `line` for the rest.
    Strings must not contain newlines. The same candidates come out in both modes by construction."""
    CHUNK = 500_000  # plain lines are flushed as one-part products of this many lines

    def __init__(self, path=None):
        self.f = open(path, 'w', encoding='utf-8', newline='') if path else None
        self.w = sys.stdout.write
        self.buf = []
        self.count = 0

    def product(self, *parts):
        # a bare str is one alternative, not a list of its characters
        parts = [p if isinstance(p, (list, tuple)) else [p] if isinstance(p, str) else list(p) for p in parts]
        if not parts or any(not p for p in parts):
            return
        n = 1
        for p in parts:
            n *= len(p)
        self.count += n
        if self.f:
            self._flush()
            last = len(parts) - 1
            for i, p in enumerate(parts):
                self.f.write(''.join((x or '<empty>') + '\n' for x in p))
                self.f.write('\x02\n' if i == last else '\x01\n')
        elif len(parts) == 1:
            self.w(''.join(x + '\n' for x in parts[0]))
        else:
            # one write per prefix (all leading parts joined), not one per candidate
            import itertools
            b = [y + '\n' for y in parts[-1]]
            if len(b) < 64 and len(parts) > 2:  # a short last part: fold it into the one before it
                b = [x + y for x in parts[-2] for y in b]
                lead = parts[:-2]
            else:
                lead = parts[:-1]
            for t in itertools.product(*lead):
                x = ''.join(t)
                self.w(''.join([x + y for y in b]))

    def line(self, s):
        self.count += 1
        if self.f:
            self.buf.append(s)
            if len(self.buf) >= self.CHUNK:
                self._flush()
        else:
            self.w(s + '\n')

    def lines(self, it):
        for s in it:
            self.line(s)

    def _flush(self):
        if self.f and self.buf:
            self.f.write(''.join((x or '<empty>') + '\n' for x in self.buf) + '\x02\n')
            self.buf = []

    def close(self):
        self._flush()
        if self.f:
            self.f.close()
            self.f = None
