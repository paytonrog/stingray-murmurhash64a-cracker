// gputhin GPU kernel (CUDA). Compiled to kernel.ptx by tools/cuda/mkptx.py; the Go side is in this folder.
#include "kernel.h"

#define M 0xc6a4a7935bd1e995ULL
#define MINV 0x5f7a0ea7e59b19bdULL
#define R 47
DEV ulong mixk(ulong k) { k *= M; k ^= k >> R; k *= M; return k; }

#define APPEND(h, k, b, wo, n) do { \
    uint _f = (n) >> 3, _r = (n) & 7, _wo = (wo); \
    if ((b) == 0) { \
        for (uint _i = 0; _i < _f; _i++) { (h) ^= mixk(words[_wo + _i]); (h) *= M; } \
        if (_r) { (k) = words[_wo + _f]; (b) = _r; } \
    } else { \
        uint _sh = 8 * (b), _rs = 64 - _sh; \
        for (uint _i = 0; _i < _f; _i++) { ulong _w = words[_wo + _i]; (h) ^= mixk((k) | (_w << _sh)); (h) *= M; (k) = _w >> _rs; } \
        if (_r) { ulong _w = words[_wo + _f]; uint _nb = (b) + _r; \
            if (_nb >= 8) { (h) ^= mixk((k) | (_w << _sh)); (h) *= M; (k) = _w >> _rs; (b) = _nb - 8; } \
            else { (k) |= _w << _sh; (b) = _nb; } } \
    } } while (0)

KERNEL void kmain(
    const ulong *words, const uint *woff, const uchar *slen,
    const uint *pstart, const uint *pcount,
    const uint *gstart, const uint *gcount, const uint *glen,
    const ulong *ldata, const uint *lbase, const uint *lmeta,
    const uint *table,       // open addressing table of thin32 targets (0 = empty); table[mask + 1] = 1 when 00000000
                             // is a target (it cannot be in the table itself)
    const uint *bitmap,      // 2^LBITS-bit local prefilter (bmwords words) on thin & lbmask
    const uint *gbitmap,     // 2^27-bit global prefilter on thin >> 5
    uint *nhits, ulong *hitp, uint *hitl,
    const ulong base, const ulong total, const uint nprefix, const uint ngroups,
    const uint mask, const uint maxhits, const uint lsplit, const uint lbmask, const uint bmwords, const ulong np)
{
    extern __shared__ uint lbm[];   // per-block copy of the local bitmap; sized by the Go side (bmwords * 4 bytes)
    for (uint i = LID; i < bmwords; i += LSIZE) lbm[i] = bitmap[i];
    __syncthreads();
    // thread = (slice sp of every last-part length group, prefix P); total = np prefixes * lsplit slices. Slice-major
    // order: the threads running at one time read the same slice of the last part.
    ulong T = base + GID;
    if (T >= total) return;
    ulong P = T % np;
    uint sp = (uint)(T / np);
    uint idx[12];
    ulong q = P;
    uint plen = 0;
    for (int p = (int)nprefix - 1; p >= 0; p--) {
        uint c = pcount[p];
        idx[p] = pstart[p] + (uint)(q % c);
        q /= c;
        plen += slen[idx[p]];
    }
    for (uint g = 0; g < ngroups; g++) {
        uint n = glen[g];
        ulong h = (ulong)(plen + n) * M;
        ulong k = 0; uint b = 0;
        for (uint p = 0; p < nprefix; p++) {
            uint s = idx[p];
            APPEND(h, k, b, woff[s], slen[s]);
        }
        uint meta = lmeta[g * 8 + b];
        uint stride = meta & 0xff, nfull = (meta >> 8) & 0xff, tail = (meta >> 16) & 1, shrt = (meta >> 17) & 1;
        uint cnt = gcount[g], e0 = gstart[g], sh = 8 * b;
        uint i0 = (uint)(((ulong)cnt * sp) / lsplit), i1 = (uint)(((ulong)cnt * (sp + 1)) / lsplit);
        uint off = lbase[g * 8 + b] + i0 * stride;
        #pragma unroll 4
        for (uint i = i0; i < i1; i++, off += stride) {
            ulong test;   // the state just before the last multiply
            if (shrt) {
                if (n == 0 && b == 0) test = h * MINV;
                else test = h ^ (k | (ldata[off] << sh));
            } else {
                ulong hh = h ^ mixk(k | (ldata[off] << sh));
                if (nfull == 0 && !tail) test = hh;
                else {
                    hh *= M;
                    uint j = 0;
                    for (; j + 1 < nfull; j++) { hh ^= ldata[off + 1 + j]; hh *= M; }
                    if (tail) {
                        if (nfull) { hh ^= ldata[off + nfull]; hh *= M; }
                        test = hh ^ ldata[off + 1 + nfull];
                    } else test = hh ^ ldata[off + nfull];
                }
            }
            ulong f = test * M; f ^= f >> R; f *= M; f ^= f >> R;
            uint th = (uint)(f >> 32);
            uint bit = th & lbmask;
            if (!(lbm[bit >> 5] & (1u << (bit & 31)))) continue;
            uint gb = th >> 5;
            if (!(gbitmap[gb >> 5] & (1u << (gb & 31)))) continue;
            uint slot = (th * 0x9E3779B1u) & mask;
            while (1) {
                uint t = table[slot];
                // 0 marks an empty slot, so a target 00000000 is not in the table: the flag after it says
                if (t == 0) { if (th != 0 || !table[mask + 1]) break; }
                if (t == th) {
                    uint w = ATOMIC_INC(nhits);
                    if (w < maxhits) { hitp[w] = P; hitl[w] = e0 + i; }
                    break;
                }
                slot = (slot + 1) & mask;
            }
        }
    }
}
