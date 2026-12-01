// gpupeel GPU kernel (CUDA). Compiled to kernel.ptx by tools/cuda/mkptx.py; the Go side is in this folder.
#include "kernel.h"

#define M 0xc6a4a7935bd1e995ULL
#define MI 0x5f7a0ea7e59b19bdULL
#define MI32 0xe59b19bdU
DEV ulong mixk(ulong k) { k *= M; k ^= k >> 47; k *= M; return k; }

// E[kit*nl + l]: state after the last block. known: the known bytes of the last block, already in place.
// A work item is the unknown characters of every kit's last block. items == list ? the launch's item numbers are read
// from `items` (the host's second pass over the few items that need a long search) : the item number is the index.
// The search fixes the m shared blocks bit by bit from bit 0: bit k of the result depends only on bits 0..k, so
// below bit 32 it runs in 32-bit arithmetic (a 64-bit multiply costs several 32-bit ones on a GPU).
KERNEL void kpeel(const ulong *__restrict__ E, const uint nk, const uint nl, const uint nu, const ulong known,
                    const uchar *__restrict__ cs, const uint ncs, const uint m, const uint maxIters,
                    uint *__restrict__ nhit, ulong *__restrict__ hitem, ulong *__restrict__ hu, const uint maxHits,
                    const ulong base, const ulong total, const ulong *__restrict__ items, const uint list)
{
    const ulong g = base + GID;
    if (g >= total) return;
    const ulong item = list ? items[g] : g;
    ulong T[16];
    ulong q = item;
    for (int k = (int)nk - 1; k >= 0; k--) {
        if (nu == 255u) {   // no hypothesised last block: the last block is one of the shared unknown blocks
            for (uint l = 0; l < nl; l++) T[k * nl + l] = E[k * nl + l];
            continue;
        }
        ulong lb = known;
        for (int j = (int)nu - 1; j >= 0; j--) { ulong qn = q / ncs; uint d = (uint)(q - qn * ncs); q = qn; lb |= ((ulong)cs[d]) << (8 * j); }
        ulong f = mixk(lb);
        for (uint l = 0; l < nl; l++) T[k * nl + l] = (E[k * nl + l] * MI) ^ f;
    }
    ulong u[3] = {0, 0, 0};
    uchar opt[64];
    int k = 0; opt[0] = 0;
    uint iters = 0; const uint nopt = 1u << m;
    while (k >= 0) {
        if (++iters > maxIters) {
            uint i = ATOMIC_INC(nhit);
            if (i < maxHits) hitem[i] = item | 0x8000000000000000ULL;
            return;
        }
        const ulong bit = 1ULL << k;
        if (opt[k] >= nopt) {
            for (uint i = 0; i < m; i++) u[i] &= (bit - 1ULL);
            k--;
            if (k >= 0) opt[k]++;
            continue;
        }
        for (uint i = 0; i < m; i++) u[i] = (u[i] & (bit - 1ULL)) | (((opt[k] >> i) & 1) ? bit : 0ULL);
        int ok = 1;
        if (k < 32) {
            const uint mask = (k == 31) ? ~0u : ((1u << (k + 1)) - 1u);
            uint d0[4];
            for (uint l = 0; l < nl && ok; l++) {
                uint x0 = (uint)T[l];
                for (uint i = 0; i < m; i++) x0 = (x0 * MI32) ^ (uint)u[i];
                x0 *= MI32;
                for (uint kk = 1; kk < nk; kk++) {
                    uint x = (uint)T[kk * nl + l];
                    for (uint i = 0; i < m; i++) x = (x * MI32) ^ (uint)u[i];
                    x *= MI32;
                    uint d = (x ^ x0) & mask;
                    if (l == 0) d0[kk] = d; else if (d != d0[kk]) { ok = 0; break; }
                }
            }
        } else {
            const ulong mask = (k == 63) ? ~0ULL : ((bit << 1) - 1ULL);
            ulong d0[4];
            for (uint l = 0; l < nl && ok; l++) {
                ulong x0 = T[l];
                for (uint i = 0; i < m; i++) x0 = (x0 * MI) ^ u[i];
                x0 *= MI;
                for (uint kk = 1; kk < nk; kk++) {
                    ulong x = T[kk * nl + l];
                    for (uint i = 0; i < m; i++) x = (x * MI) ^ u[i];
                    x *= MI;
                    ulong d = (x ^ x0) & mask;
                    if (l == 0) d0[kk] = d; else if (d != d0[kk]) { ok = 0; break; }
                }
            }
        }
        if (!ok) { opt[k]++; continue; }
        if (k == 63) {
            uint i = ATOMIC_INC(nhit);
            if (i < maxHits) { hitem[i] = item; hu[3 * i] = u[0]; hu[3 * i + 1] = u[1]; hu[3 * i + 2] = u[2]; }
            opt[k]++;
            continue;
        }
        k++; opt[k] = 0;
    }
}
