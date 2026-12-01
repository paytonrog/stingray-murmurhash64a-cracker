// cpuprod inner loops: scalar C and an AVX2 path (4 candidates per vector; the 64-bit multiply by the MurmurHash64A
// constant is built from three 32x32->64 multiplies).
#include "kernel.h"

#if defined(__x86_64__) || defined(_M_X64)
#include <immintrin.h>
#define HAVE_X86 1
#else
#define HAVE_X86 0
#endif

#define M 0xc6a4a7935bd1e995ULL
#define MINV 0x5f7a0ea7e59b19bdULL
#define R 47
#define PFB 64 // candidates per prefetch batch

static inline uint64_t mixk(uint64_t k) {
    k *= M;
    k ^= k >> R;
    k *= M;
    return k;
}

typedef struct {
    const cp_ctx *c;
    cp_hit *hits;
    int n, max;
    uint64_t P;
} sink;

// second bitmap, then the table
static __attribute__((noinline)) void slow_check(sink *s, uint64_t test, uint32_t entry) {
    const cp_ctx *c = s->c;
    if (c->use_gbm) {
        uint64_t gb = (test >> 20) & 0x7ffffff;
        if (!((c->gbitmap[gb >> 6] >> (gb & 63)) & 1)) return;
    }
    uint64_t slot = (test ^ (test >> 29)) & c->tmask;
    for (;;) {
        uint64_t t = c->table[slot];
        if (t == 0) return;
        if (t == test) {
            if (s->n < s->max) {
                s->hits[s->n].p = s->P;
                s->hits[s->n].l = entry;
            }
            s->n++;
            return;
        }
        slot = (slot + 1) & c->tmask;
    }
}

#define CHECK(test, entry)                                                          \
    do {                                                                            \
        uint64_t _t = (test);                                                       \
        if ((bitmap[(_t & lmask) >> 6] >> (_t & 63)) & 1) slow_check(s, _t, (entry)); \
    } while (0)

// one (prefix, length group): entries [0, cnt), columns at ld + j*cnt
static void group_scalar(sink *s, uint64_t h, uint64_t k, unsigned sh, const uint64_t *ld, uint32_t cnt, uint32_t e0,
                         int nfull, int tail, int shrt, uint32_t i0) {
    const uint64_t *bitmap = s->c->bitmap;
    const uint64_t lmask = s->c->lmask;
    if (shrt) {
        for (uint32_t i = i0; i < cnt; i++) CHECK(h ^ (k | (ld[i] << sh)), e0 + i);
        return;
    }
    if (!(nfull | tail)) {
        for (uint32_t i = i0; i < cnt; i++) CHECK(h ^ mixk(k | (ld[i] << sh)), e0 + i);
        return;
    }
    int nm = nfull + tail - 1;
    for (uint32_t i = i0; i < cnt; i++) {
        uint64_t t = (h ^ mixk(k | (ld[i] << sh))) * M;
        for (int j = 1; j <= nm; j++) {
            t ^= ld[(uint64_t)j * cnt + i];
            t *= M;
        }
        t ^= ld[(uint64_t)(1 + nm) * cnt + i];
        CHECK(t, e0 + i);
    }
}

#if HAVE_X86
__attribute__((target("avx2"))) static inline __m256i mulM(__m256i a, __m256i mlo, __m256i mhi) {
    __m256i lo = _mm256_mul_epu32(a, mlo);                          // a_lo * M_lo
    __m256i c1 = _mm256_mul_epu32(_mm256_srli_epi64(a, 32), mlo);   // a_hi * M_lo
    __m256i c2 = _mm256_mul_epu32(a, mhi);                          // a_lo * M_hi
    return _mm256_add_epi64(lo, _mm256_slli_epi64(_mm256_add_epi64(c1, c2), 32));
}

__attribute__((target("avx2"))) static inline __m256i mixkv(__m256i k, __m256i mlo, __m256i mhi) {
    k = mulM(k, mlo, mhi);
    k = _mm256_xor_si256(k, _mm256_srli_epi64(k, R));
    return mulM(k, mlo, mhi);
}

__attribute__((target("avx2"))) static void group_avx2(sink *s, uint64_t h, uint64_t k, unsigned sh, const uint64_t *ld,
                                                       uint32_t cnt, uint32_t e0, int nfull, int tail, int shrt) {
    const uint64_t *bitmap = s->c->bitmap;
    const uint64_t lmask = s->c->lmask;
    const __m256i mlo = _mm256_set1_epi64x((long long)(M & 0xffffffffULL));
    const __m256i mhi = _mm256_set1_epi64x((long long)(M >> 32));
    const __m256i hv = _mm256_set1_epi64x((long long)h), kv = _mm256_set1_epi64x((long long)k);
    const __m128i shc = _mm_cvtsi32_si128((int)sh);
    const __m256i lm = _mm256_set1_epi64x((long long)lmask);
    const __m256i c63 = _mm256_set1_epi64x(63);
    const __m256i one = _mm256_set1_epi64x(1);
    int nm = nfull + tail - 1;
    uint32_t i = 0;
    uint64_t tv[4] __attribute__((aligned(32)));
    uint64_t tb[PFB] __attribute__((aligned(32)));
    uint32_t nb = 0, bstart = 0;
    const int mode = s->c->filter_mode;
    for (; i + 4 <= cnt; i += 4) {
        __m256i v = _mm256_loadu_si256((const __m256i *)(ld + i));
        __m256i blk = _mm256_or_si256(kv, _mm256_sll_epi64(v, shc));
        __m256i t;
        if (shrt) {
            t = _mm256_xor_si256(hv, blk);
        } else {
            t = _mm256_xor_si256(hv, mixkv(blk, mlo, mhi));
            if (nfull | tail) {
                t = mulM(t, mlo, mhi);
                for (int j = 1; j <= nm; j++) {
                    t = _mm256_xor_si256(t, _mm256_loadu_si256((const __m256i *)(ld + (uint64_t)j * cnt + i)));
                    t = mulM(t, mlo, mhi);
                }
                t = _mm256_xor_si256(t, _mm256_loadu_si256((const __m256i *)(ld + (uint64_t)(1 + nm) * cnt + i)));
            }
        }
        if (mode == 2) {
            // batch: store the block's values and prefetch their bitmap words; test them once the block is full,
            // so the cache misses of a large bitmap overlap instead of stalling each candidate
            _mm256_store_si256((__m256i *)(tb + nb), t);
            for (int l = 0; l < 4; l++) _mm_prefetch((const char *)&bitmap[(tb[nb + l] & lmask) >> 6], _MM_HINT_T0);
            nb += 4;
            if (nb == PFB) {
                for (uint32_t j = 0; j < PFB; j++)
                    if ((bitmap[(tb[j] & lmask) >> 6] >> (tb[j] & 63)) & 1) slow_check(s, tb[j], e0 + bstart + j);
                nb = 0;
                bstart = i + 4;
            }
            continue;
        }
        if (mode == 1) {
            // gather the 4 bitmap words, test the bits, branch only when some lane passes
            __m256i idx = _mm256_srli_epi64(_mm256_and_si256(t, lm), 6);
            __m256i w = _mm256_i64gather_epi64((const long long *)bitmap, idx, 8);
            __m256i bit = _mm256_and_si256(_mm256_srlv_epi64(w, _mm256_and_si256(t, c63)), one);
            if (_mm256_testz_si256(bit, bit)) continue;
        }
        _mm256_store_si256((__m256i *)tv, t);
        for (int l = 0; l < 4; l++)
            if ((bitmap[(tv[l] & lmask) >> 6] >> (tv[l] & 63)) & 1) slow_check(s, tv[l], e0 + i + (uint32_t)l);
    }
    for (uint32_t j = 0; j < nb; j++)
        if ((bitmap[(tb[j] & lmask) >> 6] >> (tb[j] & 63)) & 1) slow_check(s, tb[j], e0 + bstart + j);
    if (i < cnt) group_scalar(s, h, k, sh, ld, cnt, e0, nfull, tail, shrt, i);
}
#endif

int cpuprod_init(cp_ctx *c, int allow_avx2) {
    c->use_avx2 = 0;
#if HAVE_X86
    if (allow_avx2 && __builtin_cpu_supports("avx2")) c->use_avx2 = 1;
#endif
    return c->use_avx2;
}

int cpuprod_run(const cp_ctx *c, uint64_t p0, uint64_t p1, cp_hit *hits, int maxhits) {
    sink sk = {c, hits, 0, maxhits, 0};
    sink *s = &sk;
    const uint64_t *bitmap = c->bitmap;
    const uint64_t lmask = c->lmask;
    uint32_t idx[16];
    for (uint64_t P = p0; P < p1; P++) {
        sk.P = P;
        uint64_t q = P, plen = 0;
        for (int p = c->nprefix - 1; p >= 0; p--) {
            uint32_t cn = c->pcount[p];
            idx[p] = c->pstart[p] + (uint32_t)(q % cn);
            q /= cn;
            plen += c->slen[idx[p]];
        }
        for (int g = 0; g < c->ngroups; g++) {
            uint64_t n = c->glen[g];
            uint64_t h = (plen + n) * M, k = 0;
            unsigned b = 0;
            for (int p = 0; p < c->nprefix; p++) {
                uint32_t sidx = idx[p];
                const uint64_t *w = c->words + c->woff[sidx];
                unsigned sl = c->slen[sidx], f = sl >> 3, r = sl & 7;
                if (b == 0) {
                    for (unsigned i = 0; i < f; i++) {
                        h ^= mixk(w[i]);
                        h *= M;
                    }
                    if (r) {
                        k = w[f];
                        b = r;
                    }
                } else {
                    unsigned sh = 8 * b, rs = 64 - sh;
                    for (unsigned i = 0; i < f; i++) {
                        uint64_t wv = w[i];
                        h ^= mixk(k | (wv << sh));
                        h *= M;
                        k = wv >> rs;
                    }
                    if (r) {
                        uint64_t wv = w[f];
                        unsigned nb = b + r;
                        if (nb >= 8) {
                            h ^= mixk(k | (wv << sh));
                            h *= M;
                            k = wv >> rs;
                            b = nb - 8;
                        } else {
                            k |= wv << sh;
                            b = nb;
                        }
                    }
                }
            }
            uint32_t meta = c->lmeta[g * 8 + b];
            int nfull = (meta >> 8) & 0xff, tail = (meta >> 16) & 1, shrt = (meta >> 17) & 1;
            uint32_t cnt = c->gcount[g], e0 = c->gstart[g];
            const uint64_t *ld = c->ldata + c->lbase[g * 8 + b];
            if (shrt && n == 0 && b == 0) { // the name ends on a block boundary with an empty last part
                CHECK(h * MINV, e0);
                continue;
            }
#if HAVE_X86
            if (c->use_avx2) {
                group_avx2(s, h, k, 8 * b, ld, cnt, e0, nfull, tail, shrt);
                continue;
            }
#endif
            group_scalar(s, h, k, 8 * b, ld, cnt, e0, nfull, tail, shrt, 0);
        }
    }
    return sk.n;
}
