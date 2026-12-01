"""Read-only lister / extractor for the NxStorage store (data/bundles*.nxa).

Format:
  DSAR container  : header 0x20 + ChunkCount * 32-byte chunk records + chunk data.
  bundles.nxa     : a DSAR whose unpacked bytes are the DSAA index.
  DSAA index      : maps each virtual file (<hash>, <hash>.stream, <hash>.gpu_resources)
                    to pieces in bundles.NN.nxa unpacked address space.

Nothing here writes to the game folder. Outputs go only where --out points (default
work/hd2/nxa/), and the script refuses any output path outside work/hd2/. The game's data folder
comes from the configured install (config.local.json, see loop/paths.py); --data overrides it.

Usage (python games/hd2/nxa.py ...):
  nxa.py info                      container headers, chunk stats, compression types
  nxa.py list [--grep HEX]         DSAA virtual files (name, size, pieces, bundles)
  nxa.py db                        bundle_database.data summary
  nxa.py loose                     inspect loose extension-less files in data/
  nxa.py extract NAME [NAME...]    rebuild virtual file(s), e.g. 9ba626afa44a3aa3 (+ .stream etc.)
  nxa.py extract-loose NAME        unpack a loose single-archive DSAR file (+ sidecars)
  nxa.py verify ARCHIVE [--ref R]  check a rebuilt archive's TOC; optionally diff it against a reference copy
"""
import argparse
import bisect
import hashlib
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'loop'))
import paths  # noqa: E402

GAME_DATA = os.path.join(paths.INSTALL, paths.INFO.get('data_subdir', 'data'))
ROOT = paths.ROOT
LOCAL = paths.WORK
DEFAULT_OUT = os.path.join(LOCAL, "nxa")


# ---------------------------------------------------------------- LZ4 block (pure Python)
def lz4_block_decompress(src, usize):
    dst = bytearray()
    i, n = 0, len(src)
    while i < n:
        tok = src[i]
        i += 1
        lit = tok >> 4
        if lit == 15:
            while True:
                b = src[i]
                i += 1
                lit += b
                if b != 255:
                    break
        dst += src[i:i + lit]
        i += lit
        if i >= n:
            break
        off = src[i] | (src[i + 1] << 8)
        i += 2
        ml = tok & 15
        if ml == 15:
            while True:
                b = src[i]
                i += 1
                ml += b
                if b != 255:
                    break
        ml += 4
        if off == 0 or off > len(dst):
            raise ValueError("bad LZ4 offset %d at %d" % (off, i))
        start = len(dst) - off
        if off >= ml:
            dst += dst[start:start + ml]
        else:
            for k in range(ml):
                dst.append(dst[start + k])
    if len(dst) != usize:
        raise ValueError("LZ4 size mismatch %d != %d" % (len(dst), usize))
    return bytes(dst)


# ---------------------------------------------------------------- DSAR
class DSAR:
    HDR = struct.Struct("<4sHHIIQ8s")
    CHUNK = struct.Struct("<QQIIBB6s")

    def __init__(self, path):
        self.path = path
        self.f = open(path, "rb")
        h = self.f.read(0x20)
        (self.magic, self.ver_major, self.ver_minor, self.count, self.header_size,
         self.unpacked_size, self.pad) = self.HDR.unpack(h)
        if self.magic != b"DSAR":
            raise ValueError("%s: not DSAR (magic %r)" % (path, self.magic))
        raw = self.f.read(self.count * 32)
        self.chunks = [self.CHUNK.unpack_from(raw, k * 32) for k in range(self.count)]
        self.uoffs = [c[0] for c in self.chunks]
        self._cache = {}

    def chunk(self, idx):
        if idx in self._cache:
            return self._cache[idx]
        uoff, poff, usz, psz, ctype, cls, _ = self.chunks[idx]
        self.f.seek(poff)
        data = self.f.read(psz)
        if ctype == 0:
            out = data
        elif ctype == 3:
            out = lz4_block_decompress(data, usz)
        else:
            raise ValueError("unknown compression type %d (chunk %d)" % (ctype, idx))
        if len(self._cache) > 64:
            self._cache.clear()
        self._cache[idx] = out
        return out

    def read(self, uoff, size):
        """Read `size` bytes at unpacked offset `uoff`."""
        out = bytearray()
        idx = bisect.bisect_right(self.uoffs, uoff) - 1
        pos = uoff
        while len(out) < size:
            c = self.chunks[idx]
            data = self.chunk(idx)
            rel = pos - c[0]
            take = data[rel:rel + (size - len(out))]
            if not take:
                raise ValueError("read past chunk %d" % idx)
            out += take
            pos += len(take)
            idx += 1
        return bytes(out)

    def read_all(self):
        return b"".join(self.chunk(k) for k in range(self.count))


# ---------------------------------------------------------------- DSAA (bundles.nxa content)
class DSAA:
    def __init__(self, blob):
        self.blob = blob
        (self.magic, self.u0, self.u1, self.nbundles, self.nfiles,
         self.marker) = struct.unpack_from("<4sIIIII", blob, 0)
        if self.magic != b"DSAA":
            raise ValueError("not DSAA: %r" % self.magic)
        self.files = []
        base = 0x18
        for k in range(self.nfiles):
            size, name_off, npieces, pieces_off = struct.unpack_from("<QIIQ", blob, base + 24 * k)
            name = self._cstr(name_off)
            pieces = []
            for p in range(npieces):
                aoff, pad0, boff, hi = struct.unpack_from("<IIII", blob, pieces_off + 16 * p)
                pieces.append((aoff, boff, hi >> 24, pad0, hi & 0xFFFFFF))
            self.files.append((name, size, pieces))
        bo = base + 24 * self.nfiles
        self.bundle_names = [self._cstr(struct.unpack_from("<I", blob, bo + 4 * k)[0])
                             for k in range(self.nbundles)]
        self.by_name = {f[0]: f for f in self.files}

    def _cstr(self, off):
        end = self.blob.index(b"\0", off)
        return self.blob[off:end].decode("ascii")


class Store:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.index_dsar = DSAR(os.path.join(data_dir, "bundles.nxa"))
        self.dsaa = DSAA(self.index_dsar.read_all())
        self._bundles = {}

    def bundle(self, k):
        if k not in self._bundles:
            self._bundles[k] = DSAR(os.path.join(self.data_dir, self.dsaa.bundle_names[k]))
        return self._bundles[k]

    def rebuild(self, name):
        _, size, pieces = self.dsaa.by_name[name]
        out = bytearray()
        for i, (aoff, boff, bidx, pad0, hilow) in enumerate(pieces):
            if pad0 or hilow:
                raise ValueError("unexpected nonzero piece padding in %s piece %d" % (name, i))
            if aoff != len(out):
                raise ValueError("piece %d of %s starts at %d, have %d" % (i, name, aoff, len(out)))
            end = pieces[i + 1][0] if i + 1 < len(pieces) else size
            out += self.bundle(bidx).read(boff, end - aoff)
        return bytes(out)


# ---------------------------------------------------------------- helpers
def safe_out(path):
    p = os.path.abspath(path)
    if os.path.commonpath([p, os.path.abspath(LOCAL)]) != os.path.abspath(LOCAL):
        sys.exit("refusing to write outside %s: %s" % (LOCAL, p))
    os.makedirs(p, exist_ok=True)
    return p


def stingray_header(b):
    if len(b) < 0x48:
        return "short(%d)" % len(b)
    magic, ntypes, nfiles = struct.unpack_from("<III", b, 0)
    return "magic=0x%08X types=%d files=%d" % (magic, ntypes, nfiles)


def cmd_info(a):
    for name in ["bundles.nxa"] + ["bundles.%02d.nxa" % k for k in range(64)]:
        p = os.path.join(a.data, name)
        if not os.path.exists(p):
            continue
        d = DSAR(p)
        types = {}
        for c in d.chunks:
            types[(c[4], c[5])] = types.get((c[4], c[5]), 0) + 1
        maxu = max(c[2] for c in d.chunks)
        print("%-15s v%d.%d chunks=%5d hdr=0x%x unpacked=%d packed=%d max_chunk=%d type/class=%s"
              % (name, d.ver_major, d.ver_minor, d.count, d.header_size, d.unpacked_size,
                 os.path.getsize(p), maxu, sorted(types.items())))
    s = Store(a.data)
    x = s.dsaa
    print("DSAA u0=0x%x u1=0x%x bundles=%d files=%d marker=0x%08x index_unpacked=%d"
          % (x.u0, x.u1, x.nbundles, x.nfiles, x.marker, len(x.blob)))


def cmd_list(a):
    s = Store(a.data)
    for name, size, pieces in s.dsaa.files:
        if a.grep and a.grep.lower() not in name:
            continue
        bs = sorted({p[2] for p in pieces})
        print("%-32s %12d pieces=%5d bundles=%s" % (name, size, len(pieces), bs))


def read_bundle_db(path):
    b = open(path, "rb").read()
    ver, n = struct.unpack_from("<II", b, 0)
    o = 8
    rows = []
    for _ in range(n):
        (k,) = struct.unpack_from("<I", b, o)
        o += 4
        names = []
        for _ in range(k):
            (ln,) = struct.unpack_from("<I", b, o)
            o += 4
            names.append(b[o:o + ln].decode("ascii"))
            o += ln
        rows.append(names)
    return ver, rows, len(b) - o


def cmd_db(a):
    ver, rows, rest = read_bundle_db(os.path.join(a.data, "bundle_database.data"))
    s = Store(a.data)
    names = set(s.dsaa.by_name)
    flat = [n for r in rows for n in r]
    hist = {}
    for r in rows:
        hist[len(r)] = hist.get(len(r), 0) + 1
    print("version=%d entries=%d trailing_bytes=%d names=%d names_per_entry=%s"
          % (ver, len(rows), rest, len(flat), sorted(hist.items())))
    print("names in DSAA: %d / %d; DSAA main archives: %d"
          % (sum(n in names for n in flat), len(flat),
             sum('.' not in n for n in names)))
    loose = {f for f in os.listdir(a.data)}
    print("names present as loose files in data/: %d" % sum(n in loose for n in flat))
    print("first rows:", rows[:3])


def cmd_loose(a):
    for fn in sorted(os.listdir(a.data)):
        if len(fn) != 16 or "." in fn:
            continue
        p = os.path.join(a.data, fn)
        with open(p, "rb") as f:
            magic = f.read(4)
        line = "%s %10d magic=%r" % (fn, os.path.getsize(p), magic)
        if magic == b"DSAR":
            d = DSAR(p)
            first = d.chunk(0)
            line += " chunks=%d unpacked=%d inner[%s]" % (d.count, d.unpacked_size, stingray_header(first))
            for ext in (".stream", ".gpu_resources"):
                sp = p + ext
                if os.path.exists(sp):
                    with open(sp, "rb") as f:
                        line += " %s:%r" % (ext, f.read(4))
        print(line)


def cmd_extract(a):
    out = safe_out(a.out)
    s = Store(a.data)
    for name in a.names:
        names = [name] if "." in name else [name + e for e in ("", ".gpu_resources", ".stream")]
        for n in names:
            if n not in s.dsaa.by_name:
                print("%s: not in DSAA index" % n)
                continue
            data = s.rebuild(n)
            dst = os.path.join(out, n)
            with open(dst, "wb") as f:
                f.write(data)
            print("%s -> %s (%d bytes, sha256 %s) %s" % (n, dst, len(data),
                  hashlib.sha256(data).hexdigest()[:16], stingray_header(data) if "." not in n else ""))


def cmd_extract_loose(a):
    out = safe_out(a.out)
    for ext in ("", ".gpu_resources", ".stream"):
        p = os.path.join(a.data, a.name + ext)
        if not os.path.exists(p):
            continue
        d = DSAR(p)
        data = d.read_all()
        dst = os.path.join(out, a.name + ext)
        with open(dst, "wb") as f:
            f.write(data)
        print("%s -> %s (%d bytes, %d chunks)" % (a.name + ext, dst, len(data), d.count))


def parse_archive(b):
    """Stingray 0xF0000011 archive TOC -> {(name, type): (offsets[3], sizes[3])}."""
    magic, ntypes, nfiles = struct.unpack_from("<III", b, 0)
    if magic != 0xF0000011:
        raise ValueError("not a Stingray archive (0x%08X)" % magic)
    base = 0x48 + 32 * ntypes
    toc = {}
    for k in range(nfiles):
        name, typ, o0, o1, o2, _, _, s0, s1, s2 = struct.unpack_from("<QQQQQQQIII", b, base + 80 * k)
        toc[(name, typ)] = ((o0, o1, o2), (s0, s1, s2))
    return toc, base + 80 * nfiles


def load_triplet(stem):
    out = []
    for ext in ("", ".stream", ".gpu_resources"):
        p = stem + ext
        out.append(open(p, "rb").read() if os.path.exists(p) else b"")
    return out


def cmd_verify(a):
    """Check a rebuilt archive's TOC is self-consistent; optionally diff resources vs a reference copy."""
    new = load_triplet(a.archive)
    toc, toc_end = parse_archive(new[0])
    bad = 0
    for key, (offs, sizes) in toc.items():
        for t in range(3):
            if sizes[t] and offs[t] + sizes[t] > len(new[t]):
                bad += 1
    print("%s: %d resources, TOC ends 0x%x, out-of-bounds spans: %d (main/stream/gpu sizes %s)"
          % (a.archive, len(toc), toc_end, bad, [len(x) for x in new]))
    if not a.ref:
        return
    ref = load_triplet(a.ref)
    rtoc, _ = parse_archive(ref[0])
    common = set(toc) & set(rtoc)
    same = [0, 0, 0]
    diff = [0, 0, 0]
    for key in common:
        for t in range(3):
            (o, s), (ro, rs) = (toc[key][0][t], toc[key][1][t]), (rtoc[key][0][t], rtoc[key][1][t])
            if not s and not rs:
                continue
            if t and not ref[t]:
                continue
            if new[t][o:o + s] == ref[t][ro:ro + rs]:
                same[t] += 1
            else:
                diff[t] += 1
    print("ref %s: %d resources; common %d; only-new %d; only-ref %d"
          % (a.ref, len(rtoc), len(common), len(set(toc) - set(rtoc)), len(set(rtoc) - set(toc))))
    print("byte-identical main/stream/gpu: %s, differing: %s" % (same, diff))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=GAME_DATA)
    ap.add_argument("--out", default=DEFAULT_OUT)
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("info")
    p = sp.add_parser("list")
    p.add_argument("--grep")
    sp.add_parser("db")
    sp.add_parser("loose")
    p = sp.add_parser("extract")
    p.add_argument("names", nargs="+")
    p = sp.add_parser("extract-loose")
    p.add_argument("name")
    p = sp.add_parser("verify")
    p.add_argument("archive", help="path to a rebuilt main archive (sidecars found by suffix)")
    p.add_argument("--ref", help="reference copy of the same archive (old build)")
    a = ap.parse_args()
    globals()["cmd_" + a.cmd.replace("-", "_")](a)


if __name__ == "__main__":
    main()
