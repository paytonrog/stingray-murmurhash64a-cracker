#!/usr/bin/env python3
"""Snapshot the installed Helldivers 2 build (offline, read-only): the resource list the loop works from, and
enough of the build to compare it with a later one.

Steam overwrites the install in place, so whatever is not captured before the next update is gone. This writes
into `work/hd2/snapshot/` (git-ignored; --out changes it):

  build.json             build id, exe version, PE timestamps, SHA-256 of every bin/ and data/game file
  manifests/             the Steam depot manifests of this build (copied from Steam/depotcache)
  bundles.nxa            the NxStorage index (6.5 MB)
  settings.ini
  resources.tsv.gz       one row per resource: type, name, SHA-1 of its main / stream / gpu bytes, sizes, archives
  archives.tsv.gz        one row per virtual archive file: name, size, SHA-1 of its TOC
  content/<sha1>.gz      the bytes of every resource of the KEEP_TYPES (state machines, entities, Lua, strings,
                         packages, levels, particles, shader libraries ...), content-addressed: the rule modules
                         read them, and they stay available after Steam has overwritten this build

The game directory is only read. Close the game first (files can be mid-update while Steam patches).

  python games/hd2/build_snapshot.py                      # full snapshot (a few minutes: hashes all data)
  python games/hd2/build_snapshot.py --skip-resources     # metadata only
  python games/hd2/build_snapshot.py --limit 50           # quick test on 50 archives

Resource hashes: each part's bytes are hashed in file order, so a hash depends only on the content, not on where
NxStorage put it; identical data in several archives is read once.
"""
import argparse
import gzip
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'loop'))
import paths  # noqa: E402
ROOT = paths.ROOT
import nxa  # noqa: E402
import steam_manifest  # noqa: E402

try:
    import lz4.block as _lz4
except ImportError:  # pure-Python fallback from nxa.py (much slower)
    _lz4 = None

INSTALL = paths.INSTALL
STEAMAPPS = paths.STEAMAPPS
PARTS = ("", ".stream", ".gpu_resources")


# ---------------------------------------------------------------- fast NxStorage reads
class FastDSAR(nxa.DSAR):
    """DSAR with C LZ4 and a small LRU (chunks can be ~100 MB, so keep few)."""

    def __init__(self, path):
        super().__init__(path)
        self._lru = OrderedDict()

    def chunk(self, idx):
        hit = self._lru.get(idx)
        if hit is not None:
            self._lru.move_to_end(idx)
            return hit
        uoff, poff, usz, psz, ctype, _, _ = self.chunks[idx]
        self.f.seek(poff)
        data = self.f.read(psz)
        if ctype == 3:
            data = _lz4.decompress(data, uncompressed_size=usz) if _lz4 else nxa.lz4_block_decompress(data, usz)
        elif ctype != 0:
            raise ValueError("%s: unknown compression type %d (chunk %d)" % (self.path, ctype, idx))
        self._lru[idx] = data
        while len(self._lru) > 6:
            self._lru.popitem(last=False)
        return data


class FastStore(nxa.Store):
    """The NxStorage index plus the loose single-archive DSAR files next to it in data/ (voice / language packs:
    `<hash>`, `<hash>.stream`, each its own DSAR). A loose file is a pseudo-bundle with one piece."""

    LOOSE = re.compile(r"^[0-9a-f]{16}(\.stream|\.gpu_resources)?$")

    def __init__(self, data_dir):
        super().__init__(data_dir)
        self.loose = []
        for fn in sorted(os.listdir(data_dir)):
            p = os.path.join(data_dir, fn)
            if not self.LOOSE.match(fn) or fn in self.dsaa.by_name:
                continue
            with open(p, "rb") as f:
                if f.read(4) != b"DSAR":
                    continue
            k = 1000 + len(self.loose)
            self._bundles[k] = d = FastDSAR(p)
            self.dsaa.by_name[fn] = (fn, d.unpacked_size, [(0, 0, k, 0, 0)])
            self.loose.append(fn)

    def bundle(self, k):
        if k not in self._bundles:
            self._bundles[k] = FastDSAR(os.path.join(self.data_dir, self.dsaa.bundle_names[k]))
        return self._bundles[k]

    def main_archives(self):
        return sorted(n for n in self.dsaa.by_name if "." not in n)

    def segments(self, vname, off, size):
        """Physical (bundle, unpacked offset, length) runs holding bytes [off, off+size) of a virtual file."""
        _, fsize, pieces = self.dsaa.by_name[vname]
        if off + size > fsize:
            raise ValueError("%s: span %d+%d past end %d" % (vname, off, size, fsize))
        starts = [p[0] for p in pieces]
        import bisect
        i = bisect.bisect_right(starts, off) - 1
        out, pos, end = [], off, off + size
        while pos < end:
            aoff, boff, bidx = pieces[i][0], pieces[i][1], pieces[i][2]
            pend = pieces[i + 1][0] if i + 1 < len(pieces) else fsize
            take = min(end, pend) - pos
            out.append((bidx, boff + (pos - aoff), take))
            pos += take
            i += 1
        return tuple(out)

    def vread(self, vname, off, size):
        return b"".join(self.bundle(b).read(u, n) for b, u, n in self.segments(vname, off, size))


def read_toc(store, name):
    head = store.vread(name, 0, 0x48)
    magic, ntypes, nfiles = struct.unpack_from("<III", head, 0)
    if magic != 0xF0000011:
        raise ValueError("%s: not a Stingray archive (0x%08X)" % (name, magic))
    base = 0x48 + 32 * ntypes
    blob = store.vread(name, 0, base + 80 * nfiles)
    rows = []
    for k in range(nfiles):
        rname, rtype, o0, o1, o2, _, _, s0, s1, s2 = struct.unpack_from("<QQQQQQQIII", blob, base + 80 * k)
        rows.append((rtype, rname, (o0, o1, o2), (s0, s1, s2)))
    return rows, hashlib.sha1(blob).hexdigest()


# Resource types whose bytes are kept in the snapshot (content/): the rule modules read them, and they stay available
# after Steam has overwritten this build. Bulk media (textures, audio, video, fonts, meshes, animation clips) are left out: ~0.2 GB raw.
# Shader libraries are kept whole (their code is in the gpu part).
KEEP_TYPES = ("state_machine entity lua strings package prefab level particles material ragdoll_profile xaml "
              "network_config bones config render_config shading_environment shading_environment_mapping "
              "camera_shake wwise_dep shader_library shader_library_group havok_physics_properties "
              "havok_ai_properties ik_skeleton hash_lookup texture_atlas vector_field mouse_cursor ah_bin "
              "wwise_metadata wwise_properties renderable").split()
KEEP_PARTS = {"shader_library": (0, 1, 2), "material": (0,)}   # default: main part only


def keep_hashes():
    from hashlookup import murmur64
    return {murmur64(t): KEEP_PARTS.get(t, (0,)) for t in KEEP_TYPES}


def inventory(store, limit=None, log=print, content_dir=None):
    names = store.main_archives()
    if limit:
        names = names[:limit]
    present = set(store.dsaa.by_name)
    jobs = {}        # segments -> list of (resource key, part)
    resources = {}   # (type, name, archive) -> [sizes, segs per part]
    archives = []
    keep = keep_hashes() if content_dir else {}
    keep_segs = set()
    t0 = time.time()
    for an in names:
        toc, toc_sha = read_toc(store, an)
        archives.append((an, store.dsaa.by_name[an][1], len(toc), toc_sha))
        for rtype, rname, offs, sizes in toc:
            segs = []
            for p, ext in enumerate(PARTS):
                if not sizes[p]:
                    segs.append(None)
                    continue
                vn = an + ext
                if vn not in present:
                    raise ValueError("%s needs %s which is not in the index" % (an, vn))
                s = store.segments(vn, offs[p], sizes[p])
                segs.append(s)
                jobs.setdefault(s, None)
            resources[(rtype, rname, an)] = (sizes, segs)
            parts = keep.get(rtype, ())
            for p in parts:
                if segs[p]:
                    keep_segs.add(segs[p])
    log("TOCs: %d archives, %d resource entries, %d distinct data spans (%.0fs)"
        % (len(archives), len(resources), len(jobs), time.time() - t0))
    # hash every distinct span once, in physical order so chunks are decompressed once
    order = sorted(jobs, key=lambda s: (s[0][0], s[0][1]))
    total = sum(n for s in order for _, _, n in s)
    done, t1, last = 0, time.time(), time.time()
    kept = 0
    for s in order:
        h = hashlib.sha1()
        blob = [] if s in keep_segs else None
        for b, u, n in s:
            data = store.bundle(b).read(u, n)
            h.update(data)
            if blob is not None:
                blob.append(data)
            done += n
        jobs[s] = h.hexdigest()
        if blob is not None:
            # content-addressed: content/<sha1[:2]>/<sha1>.gz
            d = os.path.join(content_dir, jobs[s][:2])
            os.makedirs(d, exist_ok=True)
            fp = os.path.join(d, jobs[s] + ".gz")
            if not os.path.exists(fp):
                with gzip.open(fp, "wb", compresslevel=6) as f:
                    f.write(b"".join(blob))
                kept += 1
        if time.time() - last > 30:
            last = time.time()
            log("  hashed %.1f / %.1f GB (%.0fs)" % (done / 1e9, total / 1e9, last - t1))
    log("hashed %.1f GB in %.0fs; kept %d resource blobs in content/" % (total / 1e9, time.time() - t1, kept))
    merged = {}
    for (rtype, rname, an), (sizes, segs) in resources.items():
        shas = tuple(jobs[s] if s else "-" for s in segs)
        merged.setdefault((rtype, rname, shas, sizes), []).append(an)
    return archives, merged


# ---------------------------------------------------------------- metadata
def pe_info(path):
    import pefile
    pe = pefile.PE(path, fast_load=True)
    info = {"timestamp": "0x%08X" % pe.FILE_HEADER.TimeDateStamp, "size_of_image": "0x%X" % pe.OPTIONAL_HEADER.SizeOfImage}
    try:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_RESOURCE"]])
        for fi in getattr(pe, "FileInfo", []) or []:
            for entry in fi:
                for st in getattr(entry, "StringTable", []) or []:
                    v = st.entries.get(b"FileVersion") or st.entries.get(b"ProductVersion")
                    if v:
                        info["version"] = v.decode(errors="replace")
    except Exception:  # version info is a nicety
        pass
    return info


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest().upper()


def build_id(steamapps):
    text = open(os.path.join(steamapps, "appmanifest_553850.acf"), encoding="utf-8", errors="replace").read()
    return re.search(r'"buildid"\s+"(\d+)"', text).group(1)


def matching_manifests(install):
    """The cached depot manifests whose file SHA-1s match the install (i.e. this build's)."""
    chosen = {}
    for depot, rows in steam_manifest.find_cache().items():
        for created, path, man in reversed(rows):
            probe = [n for n, f in man.files.items() if f["size"] and f["size"] < 64 << 20][:12]
            ok = bool(probe) and all(
                os.path.exists(os.path.join(install, n)) and
                hashlib.sha1(open(os.path.join(install, n), "rb").read()).hexdigest() == man.files[n]["sha1"]
                for n in probe)
            if ok:
                chosen[depot] = path
                break
    return chosen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--install", default=INSTALL)
    ap.add_argument("--steamapps", default=STEAMAPPS)
    ap.add_argument("--build", help="override the build id read from appmanifest_553850.acf")
    ap.add_argument("--out", help="default work/hd2/snapshot")
    ap.add_argument("--manifests", nargs="*", default=[],
                    help="depot manifests of this build, added to those found in Steam/depotcache by content")
    ap.add_argument("--skip-resources", action="store_true")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()

    if os.path.abspath(a.install) == os.path.abspath(INSTALL) and subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq helldivers2.exe"], capture_output=True,
            text=True).stdout.lower().count("helldivers2.exe"):
        sys.exit("Close Helldivers 2 first.")
    bid = a.build or build_id(a.steamapps)
    out = os.path.abspath(a.out or paths.SNAPSHOT)
    os.makedirs(os.path.join(out, "manifests"), exist_ok=True)
    data = os.path.join(a.install, "data")
    print("build %s -> %s" % (bid, out))

    meta = {"build": int(bid), "captured": time.strftime("%Y-%m-%d %H:%M"), "files": {}, "manifests": {}}
    exe = os.path.join(a.install, "bin", "helldivers2.exe")
    meta["exe"] = pe_info(exe) if os.path.exists(exe) else {}
    meta["game_dll"] = pe_info(os.path.join(data, "game", "game.dll"))
    for sub in ("bin", os.path.join("bin", "plugins"), os.path.join("data", "game")):
        d = os.path.join(a.install, sub)
        for fn in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            p = os.path.join(d, fn)
            if os.path.isfile(p):
                meta["files"][os.path.join(sub, fn).replace("\\", "/")] = {"size": os.path.getsize(p), "sha256": sha256(p)}
    found = matching_manifests(a.install)
    for p in a.manifests:
        found[steam_manifest.Manifest(p).depot] = p
    for depot, path in found.items():
        shutil.copy2(path, os.path.join(out, "manifests", os.path.basename(path)))
        m = steam_manifest.Manifest(path)
        meta["manifests"][str(depot)] = {"id": str(m.gid), "created": m.created_utc}
    for fn in ("bundles.nxa", "settings.ini"):
        shutil.copy2(os.path.join(data, fn), os.path.join(out, fn))
    print("exe %s, game.dll %s, manifests %s" % (meta["exe"].get("version"), meta["game_dll"]["timestamp"],
                                                  {k: v["id"] for k, v in meta["manifests"].items()}))

    if not a.skip_resources:
        store = FastStore(data)
        archives, merged = inventory(store, a.limit, content_dir=os.path.join(out, "content"))
        with gzip.open(os.path.join(out, "archives.tsv.gz"), "wt", encoding="utf-8", newline="\n") as f:
            f.write("archive\tsize\tresources\ttoc_sha1\n")
            for row in archives:
                f.write("%s\t%d\t%d\t%s\n" % row)
        with gzip.open(os.path.join(out, "resources.tsv.gz"), "wt", encoding="utf-8", newline="\n") as f:
            f.write("type\tname\tsha1_main\tsha1_stream\tsha1_gpu\tsize_main\tsize_stream\tsize_gpu\tarchives\n")
            for (rtype, rname, shas, sizes), ans in sorted(merged.items()):
                f.write("%016x\t%016x\t%s\t%s\t%s\t%d\t%d\t%d\t%s\n"
                        % (rtype, rname, shas[0], shas[1], shas[2], sizes[0], sizes[1], sizes[2], ",".join(sorted(ans))))
        meta["resources"] = {"archives": len(archives), "rows": len(merged), "limit": a.limit}
        print("resources.tsv.gz: %d rows" % len(merged))
    with open(os.path.join(out, "build.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=1)
    print("done")


if __name__ == "__main__":
    sys.exit(main())
