"""Repo hygiene: no tracked (or new, not ignored) file holds a banned term, a user's profile path, a session id or a
hard-coded drive-letter path (other than the install defaults in games/<id>/game.json).

Files are read as UTF-8, or as UTF-16 when they start with a UTF-16 byte-order mark; a file with a NUL byte in its
first 8 KiB after that is binary and skipped.

Banned terms are stored only as (length, sha256 prefix, mode), so this file never spells them. Text is lowercased and
split into word-ish tokens ([a-z0-9_-]+); every window of a banned length inside a token is hashed and compared:
  sub     window of the token itself
  squash  window of the token with '-' and '_' removed (catches multi-word names in any spelling)
  word    the whole token only
Each distinct token is checked once for the whole repo, so the scan stays fast.
Multi-word terms written with a space, '.' or '/' between the words ("two words", "two.words", "two/words") are
caught by also checking each pair of adjacent tokens on a line joined together, in squash mode (only the windows that
cross the join are hashed: the rest were checked with the single tokens).

A UUID counts as a session id only where it can be one: on a line with the word "session" or next to such a line, and
anywhere in prose (.md files, and the comments of .py files). GUIDs in data files are left alone.
"""
import hashlib
import os
import re
import subprocess
import unittest

from . import support as S

# (length, sha256(term)[:20], mode); term lowercased, '-'/'_' removed for squash
BANNED = [
    (10, '02297ddec58213a8db3f', 'squash'),
    (13, '19c450e2f830ca85b413', 'squash'),
    (11, 'c2c47f762140f0602c21', 'sub'),
    (6, '14a3df9122484ce97ddf', 'sub'),
    (4, '26f7733615a549238a29', 'word'),
    (5, '4156b63af53798fe9f95', 'word'),
]
TOKEN = re.compile(r'[a-z0-9_-]+')
PAIR = re.compile(r'([a-z0-9_-]+)[ ./]+(?=([a-z0-9_-]+))')     # adjacent tokens with only spaces, '.', '/' between
PATTERNS = [
    ('user profile path', re.compile(r'(?i)(?<![A-Za-z0-9])[a-z]:[\\/]+users[\\/]+(?!public\b)[^\\/\s"\'<>]+')),
    ('user profile path', re.compile(r'(?i)/[a-z]/users/[^/\s"\'<>]+')),
    ('user profile path', re.compile(r'/home/(?!runner\b)[a-z_][a-z0-9_.-]*')),
]
UUID = re.compile(r'(?i)\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b')
SESSION = re.compile(r'(?i)session')
DRIVE = re.compile(r'(?<![A-Za-z0-9%\\])[A-Za-z]:[\\/]{1,2}[A-Za-z0-9_ .()\-]')
SELF = os.path.relpath(os.path.abspath(__file__), S.ROOT).replace(os.sep, '/')


def _h(s):
    return hashlib.sha256(s.encode('utf-8')).hexdigest()[:20]


class TermMatcher:
    """Answers 'does this token contain a banned term?' from hashes only, with a per-token cache."""

    def __init__(self, banned):
        self.by_mode = {}
        for n, h, mode in banned:
            self.by_mode.setdefault(mode, {}).setdefault(n, set()).add(h)
        self.cache = {}
        self.pair_cache = {}

    def _windows(self, s, table, cross=None):
        """True when a window of s hashes to a banned term of its length; with cross=k, only the windows that hold
        both s[k-1] and s[k] (the ones that cross a join at k)."""
        for n, hashes in table.items():
            lo, hi = 0, len(s) - n
            if cross is not None:
                lo, hi = max(lo, cross - n + 1), min(hi, cross - 1)
            for i in range(lo, hi + 1):
                if _h(s[i:i + n]) in hashes:
                    return True
        return False

    def bad_pair(self, a, b):
        """Do tokens a and b, written next to each other with a space, '.' or '/' between, spell a squash term?"""
        table = self.by_mode.get('squash', {})
        if not table:
            return False
        k = max(table) - 1              # a window that crosses the join holds at most k characters of either side
        sa = a.replace('-', '').replace('_', '')[-k:]
        sb = b.replace('-', '').replace('_', '')[:k]
        key = (sa, sb)                  # cached on the trimmed ends, which repeat far more often than whole pairs
        r = self.pair_cache.get(key)
        if r is None:
            r = bool(sa and sb) and self._windows(sa + sb, table, cross=len(sa))
            self.pair_cache[key] = r
        return r

    def bad(self, tok):
        r = self.cache.get(tok)
        if r is None:
            r = False
            for mode, table in self.by_mode.items():
                if mode == 'word':
                    r = _h(tok) in table.get(len(tok), ())
                elif mode == 'sub':
                    r = self._windows(tok, table)
                else:
                    sq = tok.replace('-', '').replace('_', '')
                    r = self._windows(sq, table)
                if r:
                    break
            self.cache[tok] = r
        return r


def files_to_scan():
    """Tracked files plus new files git would add (not ignored)."""
    out = set(S.tracked_files())
    r = subprocess.run(['git', 'ls-files', '-z', '--others', '--exclude-standard'], cwd=S.ROOT, capture_output=True)
    if r.returncode == 0:
        out.update(f for f in r.stdout.decode('utf-8', 'replace').split('\0') if f)
    return sorted(f for f in out if os.path.isfile(os.path.join(S.ROOT, f)))


def text_of(path):
    try:
        with open(path, 'rb') as f:
            data = f.read(32 << 20)
    except OSError:
        return None
    if data[:2] in (b'\xff\xfe', b'\xfe\xff'):
        return data.decode('utf-16', 'replace')          # the BOM gives the byte order; UTF-16 text is full of NULs
    if b'\0' in data[:8192]:
        return None
    return data.decode('utf-8', 'replace')


def pairs(line):
    """Adjacent token pairs on one (lowercased) line separated only by spaces, '.' or '/' (not tabs: TSV columns are
    separate fields)."""
    return [(m.group(1), m.group(2)) for m in PAIR.finditer(line)]


def prose_part(rel, line):
    """The part of a line that is prose: all of it in a .md file, the comment in a .py file, else ''."""
    if rel.endswith('.md'):
        return line
    if rel.endswith('.py') and '#' in line:
        return line[line.index('#'):]
    return ''


def scan_text(rel, text, matcher):
    """[(file, line number, what, text)] for one file's text."""
    out = []
    low = text.lower()
    if (any(matcher.bad(t) for t in set(TOKEN.findall(low)))
            or any(matcher.bad_pair(a, b) for a, b in set(pairs(low)))):
        for i, line in enumerate(low.splitlines(), 1):
            hits = [t for t in TOKEN.findall(line) if matcher.bad(t)]
            hits += ['%s %s' % (a, b) for a, b in pairs(line) if matcher.bad_pair(a, b)]
            if hits:
                out.append((rel, i, 'banned term', ', '.join(hits)))
    if rel == SELF:
        return out                      # the path patterns below are spelled out (harmlessly) in this file
    is_game_json = re.fullmatch(r'games/[^/]+/game\.json', rel) is not None
    lines = text.splitlines()
    near_session = [bool(SESSION.search(l)) for l in lines]
    for i, line in enumerate(lines, 1):
        for what, rx in PATTERNS:
            m = rx.search(line)
            if m:
                out.append((rel, i, what, m.group(0)))
        # a UUID is a session id where it can be one: by the word "session" (this line or the next / previous one),
        # or in prose
        m = UUID.search(line if any(near_session[max(0, i - 2):i + 1]) else prose_part(rel, line))
        if m:
            out.append((rel, i, 'session id', m.group(0)))
        m = DRIVE.search(line)
        if m and not (is_game_json and '"install_default"' in line):
            if not any(rx.search(line) for _, rx in PATTERNS[:2]):
                out.append((rel, i, 'drive-letter path', line.strip()[:120]))
    return out


def scan(matcher=None):
    matcher = matcher or TermMatcher(BANNED)
    out = []
    for rel in files_to_scan():
        text = text_of(os.path.join(S.ROOT, rel))
        if text is not None:
            out += scan_text(rel, text, matcher)
    return out


class Hygiene(unittest.TestCase):
    def test_no_private_paths_or_banned_terms(self):
        found = scan()
        if found:
            by_kind = {}
            for f in found:
                by_kind.setdefault(f[2], []).append(f)
            lines = ['%d findings:' % len(found)]
            for what, fs in sorted(by_kind.items()):
                lines.append('  %s: %d' % (what, len(fs)))
                lines += ['    %s:%d  %s' % (f[0], f[1], f[3]) for f in fs[:15]]
                if len(fs) > 15:
                    lines.append('    ... %d more' % (len(fs) - 15))
            self.fail('\n'.join(lines))

    def test_banned_table_well_formed(self):
        for n, h, mode in BANNED:
            self.assertIn(mode, ('sub', 'squash', 'word'))
            self.assertTrue(n > 0 and re.fullmatch(r'[0-9a-f]{20}', h), (n, h))

    def test_matcher_on_made_up_terms(self):
        # stand-in terms (not banned) exercise each mode the same way the real table does
        m = TermMatcher([(6, _h('zqxfoo'), 'sub'), (6, _h('zqxbar'), 'squash'), (4, _h('zqxw'), 'word')])
        hits = lambda line: [t for t in TOKEN.findall(line.lower()) if m.bad(t)]
        self.assertEqual(hits('load ZQXFOO_kernel.cu'), ['zqxfoo_kernel'])
        self.assertEqual(hits('see the zqx-bar folder'), ['zqx-bar'])
        self.assertEqual(hits('zqx_bar_v2 and azqxbarb'), ['zqx_bar_v2', 'azqxbarb'])
        self.assertEqual(hits('import zqxw'), ['zqxw'])
        self.assertEqual(hits('zqxwide zqx_foo zqxba'), [])
        found = scan_text('x/planted.md', 'ok\nthe ZqxFoo tool\n', m)
        self.assertEqual([(f[1], f[2]) for f in found], [(2, 'banned term')])

    def test_matcher_on_split_words(self):
        # a squash term written as two words with spaces, '.' or '/' between; not across other punctuation or lines
        m = TermMatcher([(6, _h('zqxbar'), 'squash'), (6, _h('zqxfoo'), 'sub')])
        for line in ('the zqx bar tool', 'ZQX.BAR', 'zq/xbar', 'a zqx_ bar b', 'zqx  bar', 'zqxb ar'):
            with self.subTest(line=line):
                self.assertEqual([(f[1], f[2]) for f in scan_text('x/p.txt', 'ok\n' + line + '\n', m)],
                                 [(2, 'banned term')])
        for line in ('zqx, bar', 'zqx\nbar', 'zqx - bar', 'zq xbax', 'zqx foo'):
            with self.subTest(line=line):
                self.assertEqual(scan_text('x/p.txt', line + '\n', m), [])

    def test_utf16_files_are_read(self):
        m = TermMatcher([(6, _h('zqxfoo'), 'sub')])
        d = os.path.join(S.session_dir(), 'hygiene_utf16')
        os.makedirs(d, exist_ok=True)
        for enc in ('utf-16-le', 'utf-16-be'):
            p = os.path.join(d, enc + '.txt')
            with open(p, 'wb') as f:
                f.write('\ufeffline one\nthe zqxfoo tool\n'.encode(enc))
            with self.subTest(enc=enc):
                text = text_of(p)
                self.assertIsNotNone(text)
                self.assertEqual([(f[1], f[2]) for f in scan_text('x/p.txt', text, m)], [(2, 'banned term')])
        p = os.path.join(d, 'bin.dat')
        with open(p, 'wb') as f:
            f.write(b'zqxfoo\0\1\2')
        self.assertIsNone(text_of(p))

    def test_uuid_only_where_it_can_be_a_session_id(self):
        m = TermMatcher([])
        u = '12345678-abcd-4ef0-9876-0123456789ab'
        kinds = lambda rel, text: [(f[1], f[2]) for f in scan_text(rel, text, m)]
        self.assertEqual(kinds('x/data.json', '{"guid": "%s"}\n' % u), [])
        self.assertEqual(kinds('x/data.tsv', 'a\t%s\n' % u), [])
        self.assertEqual(kinds('x/code.py', 'GUID = "%s"\n' % u), [])
        self.assertEqual(kinds('x/code.py', 'x = 1  # from %s\n' % u), [(1, 'session id')])
        self.assertEqual(kinds('x/notes.md', 'see %s\n' % u), [(1, 'session id')])
        self.assertEqual(kinds('x/data.json', '{"session": "%s"}\n' % u), [(1, 'session id')])
        self.assertEqual(kinds('x/log.txt', 'Session:\n%s\n' % u), [(2, 'session id')])
        self.assertEqual(kinds('x/log.txt', '%s\nsession above\n' % u), [(1, 'session id')])
        self.assertEqual(kinds('x/log.txt', 'session\n\n\n%s\n' % u), [])

    def test_patterns_catch_planted_lines(self):
        samples = ['x = r"C:\\Users\\someone\\x"', 'cd /c/Users/someone/repo', 'see /home/someone/tools']
        for s in samples:
            self.assertTrue(any(rx.search(s) for _, rx in PATTERNS), s)
        self.assertTrue(UUID.search('session 12345678-abcd-4ef0-9876-0123456789ab'))
        self.assertFalse(any(rx.search('C:\\Users\\Public\\x') for _, rx in PATTERNS[:2]))
        self.assertTrue(DRIVE.search('open("D:/SteamLibrary/x")'))
        self.assertFalse(DRIVE.search('https://example.com/a'))


if __name__ == '__main__':
    unittest.main()
