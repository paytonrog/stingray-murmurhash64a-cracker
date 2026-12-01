// gpusolve GPU kernel (CUDA). Compiled to kernel.ptx by tools/cuda/mkptx.py; the Go side is in this folder.
#include "kernel.h"

#define M 0xc6a4a7935bd1e995ULL
#define MINV 0x5f7a0ea7e59b19bdULL
#define R 47
DEV ulong mixk(ulong k) { k *= M; k ^= k >> R; k *= M; return k; }
DEV ulong unmixk(ulong k) { k *= MINV; k ^= k >> R; k *= MINV; return k; }

// Appends the n bytes at words[wo..] to the running hash: h = state, k = the b pending bytes (b < 8, k is zero above them).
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

// A hit: the solved block v for beginning P, pair pi, target t.
#define HIT(P, pi, t, v) do { \
    uint _w = ATOMIC_INC(nhits); \
    if (_w < maxhits) { hitp[_w] = (P); hitpair[_w] = (pi); hitt[_w] = (t); hitv[_w] = (v); } } while (0)

// One GPU thread = one slice of the work and one fixed beginning (every part but the last; index PP).
// A slice (8 uints, made by the host so that every thread has about the same amount of work) is
//   d0, d1   a range of extra lengths d (= unknown bytes + ending length): the beginning is hashed once per d,
//            because MurmurHash64A mixes the total name length in first
//   pa, pb   a range of (ending, u) pairs; pairs are sorted by d, then by u
//   t0, t1   a range of targets
//   j0, j1   a range of entries of the last part, which is looped here
KERNEL void ksolve(
    const ulong *__restrict__ words, const uint *__restrict__ woff, const uchar *__restrict__ slen,
    const uint *__restrict__ pstart, const uint *__restrict__ pcount, const uint npp,
    const uint *__restrict__ dext, const uint *__restrict__ dstart, const uint *__restrict__ dcount,
    const uint *__restrict__ pe, const uchar *__restrict__ pu,
    const ulong *__restrict__ W, const uint nt,                 // W[((e*9+q)*nt) + t]
    const uchar *__restrict__ fullf,                            // per e*9+q: U's block is a full block
    const ulong *__restrict__ emask, const ulong *__restrict__ evalue,   // per e*9+q: known bytes after U (and zero bytes past the end)
    const uint *__restrict__ cs,
    const uint *__restrict__ slices, const uint nslice,
    uint *__restrict__ nhits, ulong *__restrict__ hitp, uint *__restrict__ hitpair, uint *__restrict__ hitt,
    ulong *__restrict__ hitv, const uint maxhits,
    const uint baseSl, const ulong baseLo, const ulong totalPP)
{
    // Thread index -> (slice, PP), slice-major: the 32 threads of a warp share one slice and have neighbouring
    // beginnings (the same lengths, mostly), so they run the same loops in step. Beginning-major order would put
    // slices of different sizes in one warp, and most of its threads would idle (measured 2-5x slower).
    // The host passes the launch's first index already divided (baseSl, baseLo), so the division here is 32-bit, or
    // a compare when totalPP is too large for that.
    const ulong y = baseLo + GID;       // GID < 2^31, baseLo < totalPP
    uint qd; ulong PP;
    if (totalPP <= 0x80000000ULL) { uint yy = (uint)y, d32 = (uint)totalPP; qd = yy / d32; PP = yy - qd * d32; }
    else { qd = y >= totalPP; PP = qd ? y - totalPP : y; }
    const uint sl = baseSl + qd;
    if (sl >= nslice) return;
    const uint *S = slices + 8 * sl;
    const uint d0 = S[0], d1 = S[1], pa = S[2], pb = S[3], t0 = S[4], t1 = S[5], j0 = S[6], j1 = S[7];

    uint idx[12];
    uint plen0 = 0;
    if ((PP >> 32) == 0) {      // 64-bit division is slow on a GPU: nearly every job fits 32 bits
        uint q = (uint)PP;
        for (int p = (int)npp - 2; p >= 0; p--) {
            uint c = pcount[p], qn = q / c;
            idx[p] = pstart[p] + (q - qn * c);
            q = qn;
            plen0 += slen[idx[p]];
        }
    } else {
        ulong q = PP;
        for (int p = (int)npp - 2; p >= 0; p--) {
            uint c = pcount[p]; ulong qn = q / c;
            idx[p] = pstart[p] + (uint)(q - qn * c);
            q = qn;
            plen0 += slen[idx[p]];
        }
    }
    const uint lc = pcount[npp - 1], ls = pstart[npp - 1];
    const ulong Pbase = PP * lc;
    for (uint di = d0; di < d1; di++) {
        uint lo = dstart[di], hi = lo + dcount[di];
        if (lo < pa) lo = pa;
        if (hi > pb) hi = pb;
        if (lo >= hi) continue;
        const uint minu = pu[lo];       // pairs of one d are sorted by u
        const uint ext = plen0 + dext[di];
        uint curl = 0xffffffffU; ulong h0 = 0, k0 = 0; uint b0 = 0;
        for (uint j = j0; j < j1; j++) {
            uint sj = ls + j, lj = slen[sj];
            uint r = (plen0 + lj) & 7;
            if (r + minu > 8) continue;     // no pair of this d fits behind a beginning of this length
            if (lj != curl) {               // (entries of the last part are sorted by length)
                curl = lj; h0 = (ulong)(ext + lj) * M; k0 = 0; b0 = 0;
                for (uint p = 0; p + 1 < npp; p++) { uint s = idx[p]; APPEND(h0, k0, b0, woff[s], slen[s]); }
            }
            ulong h = h0, k = k0; uint b = b0;
            APPEND(h, k, b, woff[sj], lj);
            const ulong P = Pbase + j;
            const ulong lowmask = r ? ((1ULL << (8 * r)) - 1) : 0;
            const ulong kl = k & lowmask;
            for (uint pi = lo; pi < hi; pi++) {
                uint u = pu[pi];
                uint qq = r + u;
                if (qq > 8) break;
                uint ei = pe[pi] * 9 + qq;
                // the block's bytes from the beginning and the ending must match, bytes past the end must be zero
                const ulong mask = emask[ei] | lowmask, want = evalue[ei] | kl;
                const ulong *Wr = W + (ulong)ei * nt;
                if (fullf[ei]) {
                    for (uint t = t0; t < t1; t++) {
                        ulong v = unmixk(Wr[t] ^ h);
                        if (((v ^ want) & mask) != 0) continue;
                        uint ok = 1;
                        for (uint i = r; i < qq; i++) {
                            uint c = (uint)(v >> (8 * i)) & 255;
                            if (!((cs[c >> 5] >> (c & 31)) & 1)) { ok = 0; break; }
                        }
                        if (ok) HIT(P, pi, t, v);
                    }
                } else {
                    const ulong hw = h ^ want;
                    for (uint t = t0; t < t1; t++) {
                        ulong z = Wr[t] ^ hw;
                        if ((z & mask) != 0) continue;
                        ulong v = z ^ want;
                        uint ok = 1;
                        for (uint i = r; i < qq; i++) {
                            uint c = (uint)(v >> (8 * i)) & 255;
                            if (!((cs[c >> 5] >> (c & 31)) & 1)) { ok = 0; break; }
                        }
                        if (ok) HIT(P, pi, t, v);
                    }
                }
            }
        }
    }
}
