// gpuprod GPU kernel (CUDA). Compiled to kernel.ptx by tools/cuda/mkptx.py; the Go side is in this folder.
#include "kernel.h"

#define M 0xc6a4a7935bd1e995ULL
#define MINV 0x5f7a0ea7e59b19bdULL
#define R 47
// The local bitmap has 2^LBITS bits (GPUPROD_LBITS, default 17). Its size is a launch parameter: the block's
// shared memory is sized by the Go side (bmwords * 4 bytes), and lbmask / use_gbm are kernel arguments.
#define GBMASK 0x7ffffffULL
DEV ulong mixk(ulong k) { k *= M; k ^= k >> R; k *= M; return k; }

#define GBM_PASS(test) (!use_gbm || (gbitmap[((test) >> 25) & (GBMASK >> 5)] & (1u << (((test) >> 20) & 31))))
// local bitmap, then global bitmap, then the table (rare)
#define CHECK(test, i) do { uint _bit = (uint)(test) & lbmask;     if ((lbm[_bit >> 5] & (1u << (_bit & 31))) && GBM_PASS(test)) {         ulong _slot = ((test) ^ ((test) >> 29)) & mask;         while (1) { ulong _t = table[_slot]; if (_t == 0) break;             if (_t == (test)) { uint _w = ATOMIC_INC(nhits); if (_w < maxhits) { hitp[_w] = P; hitl[_w] = e0 + (i); } break; }             _slot = (_slot + 1) & mask; } } } while (0)

// Append a prefix string (n bytes, packed words from wo) to the state (h, k = pending bytes, b = their count).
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
    const ulong *words,      // prefix strings packed into little-endian words
    const uint *woff,        // prefix string -> first word
    const ushort *slen,      // prefix string lengths
    const uint *pstart,      // per prefix part: first string index
    const uint *pcount,      // per prefix part: count
    const uint *gstart,      // last-part length group: first entry (index into the sorted last part)
    const uint *gcount,      // ... number of entries
    const uint *glen,        // ... entry length
    const ulong *ldata,      // pre-mixed last part, per (group, alignment) block of entries
    const uint *lbase,       // [g*8+b]: offset of the block in ldata
    const uint *lmeta,       // [g*8+b]: stride | nfull << 8 | tail << 16 | short << 17
    const ulong *table,      // open addressing table of V values (0 = empty)
    const uint *bitmap,      // 2^LBITS-bit local prefilter (bmwords words) on the low bits of V
    const uint *gbitmap,     // 2^27-bit global prefilter on (V >> 20) & GBMASK
    uint *nhits,
    ulong *hitp,             // hit: prefix index
    uint *hitl,              // hit: last-part entry index
    const ulong base, const ulong total, const uint nprefix, const uint ngroups,
    const ulong mask, const uint maxhits, const uint lsplit,
    const uint lbmask, const uint bmwords, const uint use_gbm, const ulong np)
{
    extern __shared__ uint lbm[];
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
        uint nm = nfull + tail - 1; // pre-mixed full blocks after the boundary one, before the last word
        uint z = (n == 0 && b == 0);
        #pragma unroll 4
        for (uint i = i0; i < i1; i++, off += stride) {
            ulong test;
            if (shrt) test = z ? h * MINV : h ^ (k | (ldata[off] << sh)); // the entry ends inside the pending block
            else {
                test = h ^ mixk(k | (ldata[off] << sh));
                if (nfull | tail) {
                    test *= M;
                    for (uint j = 1; j <= nm; j++) { test ^= ldata[off + j]; test *= M; }
                    test ^= ldata[off + 1 + nm];
                }
            }
            CHECK(test, i);
        }
    }
}
