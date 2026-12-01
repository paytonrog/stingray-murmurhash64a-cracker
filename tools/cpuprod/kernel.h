#include <stdint.h>

typedef struct {
    const uint64_t *words;   // prefix strings packed into little-endian words
    const uint32_t *woff;    // prefix string -> first word
    const uint8_t *slen;     // prefix string lengths
    const uint32_t *pstart;  // per prefix part: first string index
    const uint32_t *pcount;  // per prefix part: count
    int32_t nprefix;
    const uint32_t *gstart;  // last-part length group: first entry (index into the sorted last part)
    const uint32_t *gcount;  // ... number of entries
    const uint32_t *glen;    // ... entry length
    int32_t ngroups;
    const uint64_t *ldata;   // pre-mixed last part per (group, alignment), column-major: column j of entry i at base + j*count + i
    const uint32_t *lbase;   // [g*8+b]: base offset in ldata
    const uint32_t *lmeta;   // [g*8+b]: columns | nfull << 8 | tail << 16 | short << 17
    const uint64_t *table;   // open addressing table of V values (0 = empty)
    uint64_t tmask;
    const uint64_t *bitmap;  // first prefilter on the low bits of V
    uint64_t lmask;
    const uint64_t *gbitmap; // 2^27-bit prefilter on (V >> 20)
    int32_t use_gbm;
    int32_t use_avx2;        // set by cpuprod_init
    int32_t filter_mode;     // AVX2 path, first bitmap: 0 = test each vector directly, 1 = gather, 2 = prefetch in batches
} cp_ctx;

typedef struct {
    uint64_t p; // prefix combination
    uint32_t l; // last-part entry (index into the sorted last part)
} cp_hit;

// Returns 1 if the AVX2 path will be used.
int cpuprod_init(cp_ctx *c, int allow_avx2);

// Checks prefix combinations [p0, p1) against the targets. Returns the number of table matches; at most maxhits are
// stored (a larger return value means some were dropped).
int cpuprod_run(const cp_ctx *c, uint64_t p0, uint64_t p1, cp_hit *hits, int maxhits);
