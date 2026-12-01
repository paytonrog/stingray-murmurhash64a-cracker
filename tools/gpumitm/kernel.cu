// gpumitm GPU kernel (CUDA). Compiled to kernel.ptx by tools/cuda/mkptx.py; the Go side is in this folder.
#include "kernel.h"

#define M 0xc6a4a7935bd1e995ULL
#define MINV 0x5f7a0ea7e59b19bdULL
#define R 47
#define PW 4   // probes worked on together per thread in the forward pass (1, 2 and 8 were measured slower)
DEV ulong mixk(ulong k) { k *= M; k ^= k >> R; k *= M; return k; }
DEV ulong slotof(ulong k) { return k ^ (k >> 31) ^ (k >> 17); }

// read up to 8 bytes little-endian from a private buffer
DEV ulong ldp(const uchar *b, uint n) { ulong w = 0; for (uint i = 0; i < n && i < 8; i++) w |= ((ulong)b[i]) << (8 * i); return w; }

// Filter in front of the table: a bitmap with fk (1 or 2) bits set per table entry, both in one 32-bit word. A probe whose
// bits are not all set cannot be in the table, and most probes end here. The table is gigabytes, so each probe of it
// is a read from the GPU's main memory, which is what limits the forward pass; the bitmap is sized to stay in the
// GPU's cache. fsh = 64 - log2(words): the word is picked by the top bits of the key (the table's bucket by the low
// bits), the bit positions by bits 20-24 and 25-29. fk = 0: no filter.
DEV uint fmaskof(ulong y, uint fk) { uint m = 1u << ((uint)(y >> 20) & 31u); if (fk > 1) m |= 1u << ((uint)(y >> 25) & 31u); return m; }
DEV void fset(uint *flt, uint fsh, uint fk, ulong y) {
    if (!fk) return;
    if (y == 0) y = 1;
    uint m = fmaskof(y, fk); uint *w = flt + (uint)(y >> fsh);
    if ((*w & m) != m) atomicOr(w, m);
}

// The table is bucketized: 4 ulong slots per bucket (one 32-byte sector), linear probing over buckets. mask = number
// of buckets - 1. A probe is usually one aligned 32-byte load.
DEV void insert(ulong *tab, ulong mask, ulong y) {
    if (y == 0) y = 1;
    ulong bk = slotof(y) & mask;
    while (1) {
        for (uint i = 0; i < 4; i++) {
            ulong old = atomicCAS(&tab[bk * 4 + i], 0ULL, y);   // returns the old value
            if (old == 0 || old == y) return;
        }
        bk = (bk + 1) & mask;
    }
}
// One bucket: 4 slots, loaded together (same memory layout as the table: tab[4*bk .. 4*bk+3]).
struct bucket4 { ulong s0, s1, s2, s3; };   // not CUDA's built-in ulong4, whose members are 32 bits on Windows
DEV bucket4 vload4(ulong bk, const ulong *tab) {
    const ulong *p = tab + 4 * bk;
    bucket4 v; v.s0 = p[0]; v.s1 = p[1]; v.s2 = p[2]; v.s3 = p[3];
    return v;
}
// 1 = found, 0 = absent, 2 = bucket full without a match (continue with the next bucket)
DEV int bcheck(bucket4 v, ulong y) {
    if (v.s0 == y || v.s1 == y || v.s2 == y || v.s3 == y) return 1;
    if (v.s3 == 0) return 0; // slots fill in order, so a bucket with an empty slot has its last slot empty
    return 2;
}
DEV int lookup_from(const ulong *tab, ulong mask, ulong y, ulong bk) {
    while (1) {
        int r = bcheck(vload4(bk, tab), y);
        if (r != 2) return r;
        bk = (bk + 1) & mask;
    }
}

// Build: one thread per suffix in [sbase, sbase+n): decode it from the suffix parts, then for every target and
// alignment insert Y. x0[t] = unfinal(T_t) (state after the last multiply).
KERNEL void kbuild(const uchar *sb, const uint *soff, const uchar *sln,
                     const uint *sstart, const uint *scount, const uint nsp,
                     const ulong *x0, const uint nt, const uint *rs, const uint nr,
                     ulong *tab, const ulong mask, const ulong sbase, const ulong n,
                     uint *flt, const uint fsh, const uint fk)
{
    ulong gid = GID;
    if (gid >= n) return;
    ulong q = sbase + gid;
    uint idx[12];
    for (int p = (int)nsp - 1; p >= 0; p--) { uint c = scount[p]; idx[p] = sstart[p] + (uint)(q % c); q /= c; }
    uchar buf[256]; uint s = 0;
    for (uint p = 0; p < nsp; p++) { uint o = soff[idx[p]], l = sln[idx[p]]; for (uint i = 0; i < l && s < 256; i++) buf[s++] = sb[o + i]; }
    for (uint ri = 0; ri < nr; ri++) {
        uint r = rs[ri];
        if (s < 8 - r) continue;            // short suffixes are covered by the per-target short entry
        uint st = 8 - r, rem = s - st, nb = rem >> 3, tb = rem & 7;
        for (uint t = 0; t < nt; t++) {
            ulong h = x0[t];
            if (tb) h = (h * MINV) ^ ldp(buf + st + nb * 8, tb);
            for (int b = (int)nb - 1; b >= 0; b--) h = (h * MINV) ^ mixk(ldp(buf + st + b * 8, 8));
            insert(tab, mask, h * MINV);
            fset(flt, fsh, fk, h * MINV);
        }
    }
}

KERNEL void kinsert(const ulong *ys, const uint n, ulong *tab, const ulong mask, uint *flt, const uint fsh, const uint fk) {
    uint i = GID;
    if (i < n) { insert(tab, mask, ys[i]); fset(flt, fsh, fk, ys[i]); }
}

// Forward: one thread per prefix. ck* = distinct (length, chunk, short) entries per alignment r, laid out
// [rstart[r], rstart[r+1]); entries sorted by length so h_j is recomputed only when the length changes.
KERNEL void kfwd(const uchar *pb, const uint *poff, const uchar *pln,
                   const uint *pstart, const uint *pcount, const uint npp,
                   const ulong *ckv, const uchar *cks, const uchar *ckshort,
                   const uint *rstart,
                   const ulong *tab, const ulong mask,
                   uint *nhits, ulong *hitp, uint *hitc, const uint maxhits,
                   const ulong base, const ulong total,
                   const uint *flt, const uint fsh, const uint fk)
{
    ulong P = base + GID;
    if (P >= total) return;
    ulong q = P;
    uint idx[12];
    for (int p = (int)npp - 1; p >= 0; p--) { uint c = pcount[p]; idx[p] = pstart[p] + (uint)(q % c); q /= c; }
    // pack the prefix into words; full blocks are stored pre-mixed
    ulong pw[31]; ulong w = 0; uint a = 0;
    for (uint p = 0; p < npp; p++) {
        uint o = poff[idx[p]], l = pln[idx[p]];
        for (uint i = 0; i < l && a < 248; i++, a++) {
            w |= ((ulong)pb[o + i]) << (8 * (a & 7));
            if ((a & 7) == 7) { pw[a >> 3] = mixk(w); w = 0; }
        }
    }
    uint r = a & 7, j = a >> 3;
    ulong t = w;
    uint sh = 8 * r;
    uint e0 = rstart[r], e1 = rstart[r + 1];
    uint curs = 0xffffffff; ulong h = 0;
    // probes are issued 4 at a time (4 independent table loads in flight per thread)
    for (uint e = e0; e < e1; e += PW) {
        ulong key[PW];
        #pragma unroll
        for (uint u = 0; u < PW; u++) {
            uint ee = e + u < e1 ? e + u : e1 - 1;
            uint s = cks[ee];
            if (s != curs) {
                curs = s;
                h = (ulong)(a + s) * M;
                for (uint b = 0; b < j; b++) { h ^= pw[b]; h *= M; }
            }
            ulong c = ckv[ee];
            ulong k = ckshort[ee] ? (h ^ (t | (c << sh))) : (h ^ mixk(t | (c << sh)));
            key[u] = k == 0 ? 1 : k;
        }
        ulong bk[PW]; bucket4 v[PW];
        uint pass[PW];
        if (fk) {
            uint fw[PW], any = 0;
            #pragma unroll
            for (uint u = 0; u < PW; u++) fw[u] = flt[(uint)(key[u] >> fsh)];
            #pragma unroll
            for (uint u = 0; u < PW; u++) { uint m = fmaskof(key[u], fk); pass[u] = (fw[u] & m) == m && e + u < e1; any |= pass[u]; }
            if (!any) continue;
            #pragma unroll
            for (uint u = 0; u < PW; u++) if (pass[u]) { bk[u] = slotof(key[u]) & mask; v[u] = vload4(bk[u], tab); }
        } else {
            #pragma unroll
            for (uint u = 0; u < PW; u++) { pass[u] = e + u < e1; bk[u] = slotof(key[u]) & mask; v[u] = vload4(bk[u], tab); }
        }
        #pragma unroll
        for (uint u = 0; u < PW; u++) {
            if (pass[u]) {
                int res = bcheck(v[u], key[u]);
                if (res == 2) res = lookup_from(tab, mask, key[u], (bk[u] + 1) & mask);
                if (res) {
                    uint wi = ATOMIC_INC(nhits);
                    if (wi < maxhits) { hitp[wi] = P; hitc[wi] = e + u; }
                }
            }
        }
    }
}
