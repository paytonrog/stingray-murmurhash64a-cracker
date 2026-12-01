// gpulen GPU kernel (CUDA). Compiled to kernel.ptx by tools/cuda/mkptx.py; the Go side is in this folder.
#include "kernel.h"

#define M 0xc6a4a7935bd1e995ULL
#define MI 0x5f7a0ea7e59b19bdULL
#define MAXB 16
DEV ulong mixk(ulong k) { k *= M; k ^= k >> 47; k *= M; return k; }
DEV ulong unmixk(ulong k) { k *= MI; k ^= k >> 47; k *= MI; return k; }
DEV int okbytes(ulong k, const uint *csm) {
    for (int i = 0; i < 8; i++) { uint c = (uint)(k >> (8 * i)) & 255u; if (!((csm[c >> 5] >> (c & 31u)) & 1u)) return 0; }
    return 1;
}
KERNEL void klen(const uchar *btype, const ulong *bval, const uchar *sidx, uint nb,
                   const uchar *eblk, const uchar *eshift, uint ne,
                   const uchar *cs, uint ncs,
                   const ulong *s0, const ulong *send, uint nj, uint ns,
                   const uint *csm, uint maxIters, const ulong *list, uint useList,
                   uint *nhit, ulong *hitem, ulong *hu, uint maxHits,
                   ulong base, ulong total)
{
    ulong gid = base + GID;
    if (gid >= total) return;
    ulong item = useList ? list[gid] : gid;
    ulong fv[MAXB];
    for (uint b = 0; b < nb; b++) fv[b] = bval[b];
    ulong q = item;
    for (int e = (int)ne - 1; e >= 0; e--) {
        ulong d = q % ncs; q /= ncs;
        fv[eblk[e]] |= ((ulong)cs[d]) << eshift[e];
    }
    for (uint b = 0; b < nb; b++) if (btype[b] == 1) fv[b] = mixk(fv[b]);
    // Only the blocks from the first to the last solved block need re-evaluating: the known blocks before them are
    // folded into the start states, the known blocks after them are undone from the end states (each step is
    // invertible and keeps low bits in low bits).
    int first = -1, last = -1;
    for (uint b = 0; b < nb; b++) if (btype[b] == 2) { if (first < 0) first = (int)b; last = (int)b; }
    ulong st[8], en[8];
    for (uint j = 0; j < nj; j++) {
        ulong s = s0[j];
        for (int b = 0; b < first; b++) s = (s ^ fv[b]) * M;
        st[j] = s;
        ulong e = send[j];
        for (int b = (int)nb - 1; b > last; b--) e = (e * MI) ^ fv[b];
        en[j] = e;
    }
    uint n = (uint)(last - first + 1);
    ulong sv[MAXB]; uchar ss[MAXB];
    for (uint i = 0; i < n; i++) { sv[i] = fv[first + i]; ss[i] = (btype[first + i] == 2) ? sidx[first + i] : (uchar)255; }
    // Depth-first over bit positions. Bit k of every end state is (a value fixed by the lower bits) XOR (the XOR of
    // bit k of the solved blocks), so one evaluation per node gives the required parity r: the node is dead unless
    // all lengths agree on r, and then exactly 2^(ns-1) choices of bit k survive.
    ulong u[3] = {0, 0, 0};
    uchar opt[64];
    ulong rb = 0;
    int k = 0; int down = 1;
    uint iters = 0; uint nchoice = 1u << (ns - 1);
    for (;;) {
        if (down) {
            if (k == 64) {
                int good = 1;
                for (uint i = 0; i < ns && good; i++) good = okbytes(unmixk(u[i]), csm);
                if (good) {
                    uint i = ATOMIC_INC(nhit);
                    if (i < maxHits) { hitem[i] = item; hu[3 * i] = u[0]; hu[3 * i + 1] = u[1]; hu[3 * i + 2] = u[2]; }
                }
                down = 0; k = 63;
                continue;
            }
            if (++iters > maxIters) {
                uint i = ATOMIC_INC(nhit);
                if (i < maxHits) { hitem[i] = item | 0x8000000000000000ULL; }
                return;
            }
            uint r = 2;
            for (uint j = 0; j < nj; j++) {
                ulong s = st[j];
                for (uint i = 0; i < n; i++) s = (s ^ (ss[i] != 255 ? u[ss[i]] : sv[i])) * M;
                uint bv = (uint)((s ^ en[j]) >> k) & 1u;
                if (j == 0) r = bv; else if (bv != r) { r = 2; break; }
            }
            if (r == 2) { down = 0; k--; if (k < 0) break; continue; }
            rb = (rb & ~(1ULL << k)) | ((ulong)r << k);
            opt[k] = 0;
        } else {
            opt[k]++;
            if (opt[k] >= nchoice) {
                for (uint i = 0; i < ns; i++) u[i] &= ~(1ULL << k);
                k--;
                if (k < 0) break;
                continue;
            }
            down = 1;
        }
        {
            uint o = opt[k]; uint par = (uint)(rb >> k) & 1u;
            for (uint i = 0; i + 1 < ns; i++) { uint bi = (o >> i) & 1u; par ^= bi; u[i] = (u[i] & ~(1ULL << k)) | ((ulong)bi << k); }
            u[ns - 1] = (u[ns - 1] & ~(1ULL << k)) | ((ulong)par << k);
        }
        k++;
    }
}

// ---- breadth-first version: one launch per bit position over a compacted list of live search nodes ----
// kinit: per work item, fold the known blocks into per-item constants (ctx) and emit the root node if bit 0 agrees.
#define CTXW 16
KERNEL void kinit(const uchar *btype, const ulong *bval, const uchar *sidx, uint nb,
                    const uchar *eblk, const uchar *eshift, uint ne,
                    const uchar *cs, uint ncs,
                    const ulong *s0, const ulong *send, uint nj,
                    ulong base, uint count,
                    ulong *ctx, uint *fi, ulong *fu, uint *nout)
{
    uint g = (uint)GID;
    if (g >= count) return;
    ulong item = base + g;
    ulong fv[MAXB];
    for (uint b = 0; b < nb; b++) fv[b] = bval[b];
    ulong q = item;
    for (int e = (int)ne - 1; e >= 0; e--) {
        ulong d = q % ncs; q /= ncs;
        fv[eblk[e]] |= ((ulong)cs[d]) << eshift[e];
    }
    for (uint b = 0; b < nb; b++) if (btype[b] == 1) fv[b] = mixk(fv[b]);
    int first = -1, last = -1;
    for (uint b = 0; b < nb; b++) if (btype[b] == 2) { if (first < 0) first = (int)b; last = (int)b; }
    uint n = (uint)(last - first + 1);
    uint r = 2;
    for (uint j = 0; j < nj; j++) {
        ulong s = s0[j];
        for (int b = 0; b < first; b++) s = (s ^ fv[b]) * M;
        ulong e = send[j];
        for (int b = (int)nb - 1; b > last; b--) e = (e * MI) ^ fv[b];
        ctx[(ulong)g * CTXW + j] = s;
        ctx[(ulong)g * CTXW + 4 + j] = e;
        for (uint i = 0; i < n; i++) s = (s ^ (btype[first + i] == 2 ? 0ULL : fv[first + i])) * M;
        uint bv = (uint)(s ^ e) & 1u;
        if (j == 0) r = bv; else if (bv != r) r = 2;
    }
    for (uint i = 0; i < n; i++) ctx[(ulong)g * CTXW + 8 + i] = fv[first + i];
    if (r == 2) return;
    uint idx = ATOMIC_INC(nout);
    fi[idx] = g | (r << 31);
    fu[3ULL * idx] = 0; fu[3ULL * idx + 1] = 0; fu[3ULL * idx + 2] = 0;
}

// kstep: a node has bits 0..k-1 of the solved blocks fixed and knows the parity r that bit k must have. Each of the
// 2^(ns-1) choices of bit k is a child; a child lives if all lengths agree on the parity of bit k+1.
//
// cnt[k] = number of nodes in the input list (written by the launch before this one: kinit for k = 0), cnt[k + 1]
// counts the children written, cnt[NHIT] the solutions. The node count comes from device memory, not from an
// argument, so the host can queue the launches of several bit positions without waiting for each count: the launch
// only has to be at least cnt[k] threads wide, and blocks past the end of the list return at once.
#define NHIT 65
KERNEL void kstep(uint k, const ulong *ctx, const uchar *ss, uint n, uint nj, uint ns,
                    const uint *fi, const ulong *fu,
                    uint *gi, ulong *gu, uint *cnt, uint cap,
                    const uint *csm, ulong *hitem, ulong *hu, uint maxHits)
{
    uint nin = cnt[k];
    if (nin > cap) nin = cap;   // the list was full: the host sees cnt[k] > cap and redoes the batch in halves
    if ((uint)blockIdx.x * (uint)blockDim.x >= nin) return;   // the whole block is past the end (before any barrier)
    uint *nout = cnt + k + 1;
    uint *nhit = cnt + NHIT;
    // Output slots are reserved once per block (one atomic add for 256 threads), not once per child or per warp:
    // both of those were measured slower (the atomic adds on one counter cost more than the scan below).
    __shared__ uint lcnt[256];   // the block size is 256 (const local in main.go)
    __shared__ uint gbase;
    uint lid = (uint)LID;
    uint g = (uint)GID;
    uint act = g < nin;
    uint w = act ? fi[g] : 0u;
    uint it = w & 0x7fffffffu;
    uint r = w >> 31;
    ulong p0 = 0, p1 = 0, p2 = 0;
    if (act) { p0 = fu[3ULL * g]; p1 = fu[3ULL * g + 1]; p2 = fu[3ULL * g + 2]; }
    const ulong *cx = ctx + (ulong)it * CTXW;
    // The 2^(ns-1) children (at most 4) are worked out together, child o in bits 2o and 2o+1 of a small word ("field
    // o"). P0..P2: bit k of solved block 0..2 for each child, in the low bit of its field. The last solved block takes
    // whatever makes the parity r; the others count through the choices.
    uint P0, P1 = 0, P2 = 0, valid;
    if (ns == 1) { P0 = 0x55u * r; valid = 0x02u; }
    else if (ns == 2) { P0 = 0x44u; P1 = (0x55u * r) ^ 0x44u; valid = 0x0Au; }
    else { P0 = 0x44u; P1 = 0x50u; P2 = (0x55u * r) ^ 0x14u; valid = 0xAAu; }
    if (k == 63) {   // the last bit: every choice with the right parity is a full candidate
        for (uint o = 0; o < 4; o++) {
            if (!act || !((valid >> (2 * o + 1)) & 1u)) continue;
            ulong u[3];
            u[0] = p0 | ((ulong)((P0 >> (2 * o)) & 1u) << 63);
            u[1] = p1 | ((ulong)((P1 >> (2 * o)) & 1u) << 63);
            u[2] = p2 | ((ulong)((P2 >> (2 * o)) & 1u) << 63);
            int good = 1;
            for (uint i = 0; i < ns && good; i++) good = okbytes(unmixk(u[i]), csm);
            if (good) {
                uint h = ATOMIC_INC(nhit);
                if (h < maxHits) { hitem[h] = (ulong)it; hu[3 * h] = u[0]; hu[3 * h + 1] = u[1]; hu[3 * h + 2] = u[2]; }
            }
        }
        return;   // no children; the whole launch takes this branch, so no thread is left waiting at the barrier below
    }
    // Per block position: the value XORed into the chain with the parent's bits (xs), and bits k, k+1 of it for
    // every child (V: the children differ in bit k of the solved blocks only).
    ulong slw = *(const ulong *)ss;   // 8 bytes: which solved block each position is, 255 = a constant block
    ulong xs[8]; uint V[8];
    #pragma unroll
    for (uint i = 0; i < 8; i++) {
        xs[i] = 0; V[i] = 0;
        if (i < n) {
            uint s = (uint)(slw >> (8 * i)) & 255u;
            if (s == 0) { xs[i] = p0; V[i] = P0; }
            else if (s == 1) { xs[i] = p1; V[i] = P1; }
            else if (s == 2) { xs[i] = p2; V[i] = P2; }
            else { xs[i] = cx[8 + i]; V[i] = 0x55u * ((uint)(xs[i] >> k) & 3u); }
        }
    }
    // One full evaluation per length with the parent's bits (bit k of every solved block still 0). All children share
    // the bits below k, so for bits k and k+1 each chain step is  t' = ((t ^ v) + c) mod 4  (M is 1 mod 4), where c is
    // the carry coming up from the lower bits. The same step is done for all children at once on the 2-bit fields.
    // A child lives if every length gives the same bit k+1 (the high bit of its field).
    uint B0 = 0, dead = 0;
    #pragma unroll
    for (uint j = 0; j < 4; j++) {
        if (j < nj) {
            ulong s = cx[j];
            uint T = 0x55u * ((uint)(s >> k) & 3u);
            #pragma unroll
            for (uint i = 0; i < 8; i++) {
                if (i < n) {
                    ulong x = s ^ xs[i];
                    s = x * M;
                    uint C = 0x55u * (((uint)(s >> k) - (uint)(x >> k)) & 3u);
                    uint X = T ^ V[i];
                    T = ((X & 0x55u) + (C & 0x55u)) ^ ((X ^ C) & 0xAAu);
                }
            }
            uint B = (T ^ (0x55u * ((uint)(cx[4 + j] >> k) & 3u))) & 0xAAu;
            if (j == 0) B0 = B; else dead |= B ^ B0;
        }
    }
    uint alive = act ? (~dead & valid) : 0u;   // bit 2o+1: child o lives
    uint nc = (uint)__popc(alive);
    lcnt[lid] = nc;
    __syncthreads();
    if (lid == 0) {
        uint tot = 0;
        uint lsz = (uint)LSIZE;
        for (uint i = 0; i < lsz; i++) { uint c = lcnt[i]; lcnt[i] = tot; tot += c; }
        gbase = tot ? ATOMIC_ADD(nout, tot) : 0u;
    }
    __syncthreads();
    uint idx = gbase + lcnt[lid];
    #pragma unroll
    for (uint o = 0; o < 4; o++) {
        if ((alive >> (2 * o + 1)) & 1u) {
            if (idx < cap) {
                gi[idx] = it | (((B0 >> (2 * o + 1)) & 1u) << 31);
                gu[3ULL * idx] = p0 | ((ulong)((P0 >> (2 * o)) & 1u) << k);
                gu[3ULL * idx + 1] = p1 | ((ulong)((P1 >> (2 * o)) & 1u) << k);
                gu[3ULL * idx + 2] = p2 | ((ulong)((P2 >> (2 * o)) & 1u) << k);
            }
            idx++;
        }
    }
}
