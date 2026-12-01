// gpukey GPU kernel (CUDA). Compiled to kernel.ptx by tools/cuda/mkptx.py; the Go side is in this folder.
#include "kernel.h"

#define M 0xc6a4a7935bd1e995ULL
DEV ulong mixk(ulong k) { k *= M; k ^= k >> 47; k *= M; return k; }

// A candidate is  <pending bytes of the prefix> <n swept characters> <suffix>: at most 64 bytes = 8 words.
//   h0     state after the prefix's full blocks (the name length is already mixed in)
//   tmpl   the 8 words with the prefix's pending bytes and the suffix in place, zero where the swept characters go
//   p0     byte position of the first swept character; L = the bytes after the prefix's full blocks
// One GPU thread fixes the first n-kin swept characters (its index, the last of them least significant) and loops
// the last kin (1 or 2) itself: only the word holding the last character changes in the inner loop, and the
// division that turns an index into characters is done once per thread instead of once per candidate.
// Targets: a bitmap over the low bits of the id (bmMask+1 bits), then a binary search in the sorted list tg.
KERNEL void kkey(const ulong h0, const ulong *__restrict__ tmpl, const uint p0, const uint L, const uint n, const uint kin,
                 const uchar *__restrict__ cs, const uint ncs,
                 const uint *__restrict__ bm, const uint bmMask, const uint *__restrict__ tg, const uint nt,
                 uint *__restrict__ nhit, ulong *__restrict__ hitem, uint *__restrict__ hval, const uint maxHits,
                 const ulong base, const ulong total)
{
    const ulong tid = base + GID;
    if (tid >= total) return;
    ulong w[8];
    for (uint i = 0; i < 8; i++) w[i] = tmpl[i];
    const uint nout = n - kin;
    if ((tid >> 32) == 0) {     // 64-bit division is slow on a GPU
        uint q = (uint)tid;
        for (int i = (int)nout - 1; i >= 0; i--) {
            uint qn = q / ncs, p = p0 + i;
            w[p >> 3] |= (ulong)cs[q - qn * ncs] << (8 * (p & 7));
            q = qn;
        }
    } else {
        ulong q = tid;
        for (int i = (int)nout - 1; i >= 0; i--) {
            ulong qn = q / ncs; uint p = p0 + i;
            w[p >> 3] |= (ulong)cs[(uint)(q - qn * ncs)] << (8 * (p & 7));
            q = qn;
        }
    }
    const uint nb = L >> 3, tail = L & 7;
    const uint pB = p0 + n - 1, wiB = pB >> 3, shB = 8 * (pB & 7);     // the last swept character
    const uint pA = pB - 1, wiA = pA >> 3, shA = 8 * (pA & 7);         // the one before it (kin == 2)
    const uint n1 = (kin == 2) ? ncs : 1;
    const ulong wA0 = (kin == 2) ? w[wiA] : 0;
    const ulong item0 = tid * ((kin == 2) ? ncs * ncs : ncs);
    for (uint c1 = 0; c1 < n1; c1++) {
        if (kin == 2) w[wiA] = wA0 | ((ulong)cs[c1] << shA);
        ulong hp = h0;
        for (uint b = 0; b < wiB; b++) { hp ^= mixk(w[b]); hp *= M; }
        const ulong wB0 = w[wiB];
        for (uint c2 = 0; c2 < ncs; c2++) {
            ulong x = wB0 | ((ulong)cs[c2] << shB);
            ulong h = hp;
            if (wiB < nb) {
                h ^= mixk(x); h *= M;
                for (uint b = wiB + 1; b < nb; b++) { h ^= mixk(w[b]); h *= M; }
                if (tail) { h ^= w[nb]; h *= M; }
            } else {            // the last character is in the tail
                h ^= x; h *= M;
            }
            h ^= h >> 47; h *= M; h ^= h >> 47;
            uint v = (uint)(h >> 32);
            uint ix = v & bmMask;
            if (!((bm[ix >> 5] >> (ix & 31u)) & 1u)) continue;
            uint lo = 0, hi = nt;       // first index with tg[i] >= v
            while (lo < hi) { uint mid = (lo + hi) >> 1; if (tg[mid] < v) lo = mid + 1; else hi = mid; }
            if (lo < nt && tg[lo] == v) {
                uint k = ATOMIC_INC(nhit);
                if (k < maxHits) { hitem[k] = item0 + c1 * ncs + c2; hval[k] = v; }
            }
        }
    }
}
