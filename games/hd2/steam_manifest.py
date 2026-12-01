#!/usr/bin/env python3
"""Read Steam depot manifests (offline, read-only).

Steam keeps the manifest of every depot it installed in `Steam/depotcache/<depot>_<manifest id>.manifest`, and
usually keeps the previous build's next to it for a while after an update. A manifest lists every file of the depot
with its size, SHA-1 and its ~1 MiB chunks (offset, size, SHA-1 of the uncompressed chunk). Diffing two manifests shows
exactly which files changed and which byte ranges of each file are new data, without the old files.

Format: sections of (u32 magic, u32 length, protobuf). 0x71F617D0 payload (repeated FileMapping: 1 name, 2 size,
3 flags, 5 sha_content, 6 chunks {1 sha, 2 crc, 3 offset, 4 cb_original, 5 cb_compressed}), 0x1F4812BE metadata
(1 depot, 2 manifest id, 3 creation time, 4 filenames encrypted, 5 original size, 6 compressed size, 7 file count),
0x1B81B817 signature, 0xD017F671 end. Manifests in depotcache have readable file names.

  python games/hd2/steam_manifest.py show  <file.manifest>
  python games/hd2/steam_manifest.py diff  <old.manifest> <new.manifest>
  python games/hd2/steam_manifest.py cache [--steam <Steam folder>]    # what depotcache holds for Helldivers 2's depots

The default Steam folder is the one the configured hd2 install is in (loop/paths.py); if that folder has no
depotcache/ (an install in another Steam library), the Steam folder of game.json's install_default.
"""
import argparse
import datetime
import os
import re
import struct
import sys

_d = os.path.dirname(os.path.abspath(__file__))
while not os.path.isfile(os.path.join(_d, 'loop', 'paths.py')):
    _d = os.path.dirname(_d)
sys.path.insert(0, os.path.join(_d, 'loop'))
os.environ.setdefault('STINGRAY_GAME', 'hd2')
import paths  # noqa: E402

PAYLOAD, METADATA, SIGNATURE, END = 0x71F617D0, 0x1F4812BE, 0x1B81B817, 0xD017F671
STEAM = os.path.dirname(paths.STEAMAPPS)   # <Steam>/steamapps/common/<game> is the install
if not os.path.isdir(os.path.join(STEAM, "depotcache")):
    # an install in another Steam library: depotcache is only in the Steam folder itself (game.json's default)
    STEAM = os.path.abspath(os.path.join(paths.INFO.get("install_default", ""), "..", "..", ".."))
HD2_DEPOTS = (553851, 553853, 553854)


def _varint(b, i):
    r = s = 0
    while True:
        c = b[i]
        i += 1
        r |= (c & 0x7F) << s
        s += 7
        if c < 0x80:
            return r, i


def _fields(b):
    i, out = 0, []
    while i < len(b):
        key, i = _varint(b, i)
        field, wire = key >> 3, key & 7
        if wire == 0:
            v, i = _varint(b, i)
        elif wire == 1:
            v, i = b[i:i + 8], i + 8
        elif wire == 5:
            v, i = b[i:i + 4], i + 4
        elif wire == 2:
            n, i = _varint(b, i)
            v, i = b[i:i + n], i + n
        else:
            raise ValueError("unsupported protobuf wire type %d" % wire)
        out.append((field, v))
    return out


class Manifest:
    def __init__(self, path):
        self.path = path
        data = open(path, "rb").read()
        sections, i = {}, 0
        while i + 8 <= len(data):
            magic, n = struct.unpack_from("<II", data, i)
            i += 8
            if magic == END:
                break
            sections[magic] = data[i:i + n]
            i += n
        meta = dict(_fields(sections[METADATA]))
        self.depot = meta.get(1)
        self.gid = meta.get(2)
        self.created = meta.get(3, 0)
        self.encrypted_names = bool(meta.get(4, 0))
        self.files = {}
        for field, v in _fields(sections[PAYLOAD]):
            if field != 1:
                continue
            fm, chunks = {}, []
            for f2, v2 in _fields(v):
                if f2 == 6:
                    c = dict(_fields(v2))
                    chunks.append((c.get(3, 0), c.get(4, 0), c[1].hex()))
                else:
                    fm[f2] = v2
            name = fm[1].decode("utf-8", "replace").replace("\\", "/")
            sha = fm.get(5, b"").hex()
            self.files[name] = {"size": fm.get(2, 0), "flags": fm.get(3, 0), "sha1": sha, "chunks": sorted(chunks)}

    @property
    def created_utc(self):
        return datetime.datetime.fromtimestamp(self.created, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def diff(old, new):
    """Per file: status and the byte ranges of `new` whose chunk SHA-1 does not occur anywhere in `old`'s file."""
    rows = []
    for name in sorted(set(old.files) | set(new.files)):
        a, b = old.files.get(name), new.files.get(name)
        if a is None:
            rows.append((name, "added", None, b["size"], [(0, b["size"])]))
        elif b is None:
            rows.append((name, "removed", a["size"], None, []))
        elif a["sha1"] == b["sha1"] and a["size"] == b["size"]:
            continue
        else:
            known = {c[2] for c in a["chunks"]}
            ranges = [(off, off + size) for off, size, sha in b["chunks"] if sha not in known]
            rows.append((name, "changed", a["size"], b["size"], ranges))
    return rows


def find_cache(steam=STEAM, depots=HD2_DEPOTS):
    """{depot: [(created, path, manifest), ...] oldest first} for the depot manifests Steam still caches."""
    out = {}
    cache = os.path.join(steam, "depotcache")
    if not os.path.isdir(cache):
        sys.exit("steam_manifest: no depotcache/ in %r: pass --steam <Steam folder> (the folder holding steam.exe), "
                 "or set hd2's install in config.local.json" % (steam or ""))
    for fn in os.listdir(cache):
        m = re.match(r"(\d+)_(\d+)\.manifest$", fn)
        if m and int(m.group(1)) in depots:
            man = Manifest(os.path.join(cache, fn))
            out.setdefault(int(m.group(1)), []).append((man.created, os.path.join(cache, fn), man))
    for v in out.values():
        v.sort()
    return out


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("show")
    p.add_argument("manifest")
    p = sp.add_parser("diff")
    p.add_argument("old")
    p.add_argument("new")
    p = sp.add_parser("cache")
    p.add_argument("--steam", default=STEAM)
    a = ap.parse_args()
    if a.cmd == "show":
        m = Manifest(a.manifest)
        print("depot %s manifest %s created %s files %d encrypted_names %s"
              % (m.depot, m.gid, m.created_utc, len(m.files), m.encrypted_names))
        for name, f in sorted(m.files.items()):
            print("%12d %s %4d chunks  %s" % (f["size"], f["sha1"], len(f["chunks"]), name))
    elif a.cmd == "diff":
        old, new = Manifest(a.old), Manifest(a.new)
        print("old %s (%s)  new %s (%s)" % (old.gid, old.created_utc, new.gid, new.created_utc))
        for name, status, osz, nsz, ranges in diff(old, new):
            newbytes = sum(e - s for s, e in ranges)
            print("%-8s %-60s %12s -> %12s  new data %12d (%5.1f%%)"
                  % (status, name, osz, nsz, newbytes, 100.0 * newbytes / max(1, nsz or 1)))
    else:
        for depot, rows in sorted(find_cache(a.steam).items()):
            for created, path, m in rows:
                print("%d %20d %s %6d files  %s" % (depot, m.gid, m.created_utc, len(m.files), path))


if __name__ == "__main__":
    sys.exit(main())
