// cpuprod: CPU product-mode MurmurHash64A name cracker with gpuprod's algorithm and interface.
//
//	cpuprod <targets.tsv> <out.tsv> <part1.txt> [part2.txt ...]      (longest part LAST, like gpuprod)
//
// Every concatenation of one line from each part file (a line `<empty>` = empty string) is checked against the
// 64-bit targets (`kind<TAB>64<TAB>hash` lines or bare 16-hex lines). Hits are verified with a full hash and appended
// to out.tsv as `kind<TAB>hash<TAB>name`.
//
// The inner loops are C (kernel.c) with an AVX2 path: 4 candidates per vector. Same tricks as gpuprod, on CPU threads:
//   - a worker takes one combination of parts 1..n-1 (the prefix) and loops over the last part; the prefix is hashed
//     once per last-part length group (MurmurHash64A mixes the total length in first);
//   - the last part is pre-mixed for each of the 8 prefix alignments, so a full block costs one multiply;
//   - targets are stored as the state before the hash's last multiply, so the finalizer is never computed;
//   - prefilter bitmaps before the target table: a first bitmap sized to the target count (about 32 bits per target,
//     2^15 to 2^24 bits), then 2^27 bits, then an open-addressing table.
//
// Limits: part lines over 255 bytes are skipped; at most 17 parts. A name is written once even if reached twice.
// A chunk (about 2M candidates) with more hits than the hit buffer holds (16,384 at first) grows the buffer and is
// rerun, so no hit is lost.
//
// Environment (all optional):
//
//	CPUPROD_THREADS  worker threads (default: all logical CPUs; 0 = the default; not an integer is an error)
//	CPUPROD_LBITS    bits of the first bitmap, 6..32 (default: about 32 per target, 15..24; any other value is an
//	                 error)
//	CPUPROD_GBM      0 = skip the second (2^27-bit) bitmap (default: on)
//	CPUPROD_AVX2     0 = use the scalar C path even where AVX2 exists (default: AVX2 when the CPU has it)
//	CPUPROD_FILTER   direct | gather | prefetch: how the AVX2 path tests the first bitmap (default direct)
//
// Build: cgo, needs gcc: CGO_ENABLED=1 go build -o cpuprod .
package main

/*
#cgo CFLAGS: -O3
#include <stdlib.h>
#include "kernel.h"
*/
import "C"

import (
	"bufio"
	"fmt"
	"math/bits"
	"os"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
	"unsafe"
)

const (
	mConst = 0xc6a4a7935bd1e995
	mInv   = 0x5f7a0ea7e59b19bd // m * mInv == 1 mod 2^64
	rConst = 47
)

func mixk(k uint64) uint64 {
	k *= mConst
	k ^= k >> rConst
	k *= mConst
	return k
}

func murmur64(b []byte) uint64 {
	h := uint64(len(b)) * mConst
	n := len(b) / 8
	for i := 0; i < n; i++ {
		h ^= mixk(le64(b[i*8:]))
		h *= mConst
	}
	if t := b[n*8:]; len(t) > 0 {
		h ^= le64(t)
		h *= mConst
	}
	h ^= h >> rConst
	h *= mConst
	h ^= h >> rConst
	return h
}

func le64(b []byte) uint64 {
	var w uint64
	for i := 0; i < 8 && i < len(b); i++ {
		w |= uint64(b[i]) << (8 * i)
	}
	return w
}

func unxs(x uint64) uint64 { return x ^ (x >> rConst) }

// preLast: the state just before MurmurHash64A's final multiply, for a final hash t.
func preLast(t uint64) uint64 { return unxs(unxs(t)*mInv) * mInv }

func readParts(path string) []string {
	f, err := os.Open(path)
	if err != nil {
		fail(err)
	}
	defer f.Close()
	var out []string
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	for sc.Scan() {
		l := strings.TrimRight(sc.Text(), "\r")
		if l == "" {
			continue
		}
		if l == "<empty>" {
			l = ""
		}
		if len(l) > 255 {
			continue
		}
		out = append(out, l)
	}
	if err := sc.Err(); err != nil {
		fail(fmt.Sprintf("%s: %v", path, err))
	}
	return out
}

func readTargets(path string) map[uint64]string {
	f, err := os.Open(path)
	if err != nil {
		fail(err)
	}
	defer f.Close()
	t := map[uint64]string{}
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		p := strings.Split(strings.TrimSpace(sc.Text()), "\t")
		kind, hx := "resource", p[len(p)-1]
		if len(p) >= 3 {
			kind = p[0]
			if p[1] != "64" {
				continue
			}
		}
		if len(hx) != 16 {
			continue
		}
		v, err := strconv.ParseUint(hx, 16, 64)
		if err == nil && v != 0 {
			t[v] = kind
		}
	}
	if err := sc.Err(); err != nil {
		fail(fmt.Sprintf("%s: %v", path, err))
	}
	return t
}

// envInt: a positive integer from the environment; unset, 0 or negative = def; not an integer = an error (as in the
// GPU tools).
func envInt(name string, def int) int {
	s := os.Getenv(name)
	if s == "" {
		return def
	}
	v, err := strconv.Atoi(s)
	if err != nil {
		fail(fmt.Sprintf("%s=%q is not an integer", name, s))
	}
	if v > 0 {
		return v
	}
	return def
}

func fail(err any) {
	fmt.Fprintln(os.Stderr, "cpuprod:", err)
	os.Exit(1)
}

type hit struct {
	p uint64 // prefix combination
	l uint32 // last-part entry (index into the sorted last part)
}

func main() {
	if len(os.Args) < 4 {
		fmt.Fprintln(os.Stderr, "usage: cpuprod <targets.tsv> <out.tsv> <part1.txt> [part2.txt ...]  (longest part last)")
		os.Exit(2)
	}
	targets := readTargets(os.Args[1])
	if len(targets) == 0 {
		fail("no 64-bit targets")
	}
	var parts [][]string
	for _, p := range os.Args[3:] {
		ps := readParts(p)
		if len(ps) == 0 {
			fail("empty part file " + p)
		}
		parts = append(parts, ps)
	}
	if len(parts) == 1 {
		parts = append([][]string{{""}}, parts...)
	}
	prefix, last := parts[:len(parts)-1], parts[len(parts)-1]

	// prefix strings packed into little-endian words
	var words []uint64
	var woff []uint32
	var slen []uint8
	var pstart, pcount []uint32
	total := uint64(1)
	for _, ps := range prefix {
		pstart = append(pstart, uint32(len(woff)))
		pcount = append(pcount, uint32(len(ps)))
		for _, s := range ps {
			woff = append(woff, uint32(len(words)))
			slen = append(slen, uint8(len(s)))
			for j := 0; j < len(s); j += 8 {
				words = append(words, le64([]byte(s[j:])))
			}
		}
		hi, lo := bits.Mul64(total, uint64(len(ps)))
		if hi != 0 {
			fail("prefix product too large")
		}
		total = lo
	}
	words = append(words, 0)

	// last part: sorted by length, grouped, pre-mixed per alignment
	lastSorted := append([]string(nil), last...)
	sort.SliceStable(lastSorted, func(i, j int) bool { return len(lastSorted[i]) < len(lastSorted[j]) })
	var gstart, gcount, glen []uint32
	for i, s := range lastSorted {
		if i == 0 || len(s) != len(lastSorted[i-1]) {
			gstart = append(gstart, uint32(i))
			glen = append(glen, uint32(len(s)))
			gcount = append(gcount, 0)
		}
		gcount[len(gcount)-1]++
	}
	var ldata []uint64
	lbase := make([]uint32, len(gstart)*8)
	lmeta := make([]uint32, len(gstart)*8)
	for g := range gstart {
		n := int(glen[g])
		cnt := int(gcount[g])
		for b := 0; b < 8; b++ {
			lbase[g*8+b] = uint32(len(ldata))
			first := 8 - b
			if n < first {
				lmeta[g*8+b] = 1 | 1<<17
				for i := 0; i < cnt; i++ {
					ldata = append(ldata, le64([]byte(lastSorted[int(gstart[g])+i])))
				}
				continue
			}
			rem := n - first
			nfull, tail := rem/8, rem%8
			cols := 1 + nfull
			t := uint32(0)
			if tail > 0 {
				cols++
				t = 1
			}
			lmeta[g*8+b] = uint32(cols) | uint32(nfull)<<8 | t<<16
			// column-major: column j of entry i at base + j*cnt + i (contiguous vector loads)
			base := len(ldata)
			ldata = append(ldata, make([]uint64, cols*cnt)...)
			for i := 0; i < cnt; i++ {
				s := []byte(lastSorted[int(gstart[g])+i])
				ldata[base+i] = le64(s[:first])
				for j := 0; j < nfull; j++ {
					ldata[base+(1+j)*cnt+i] = mixk(le64(s[first+8*j : first+8*j+8]))
				}
				if tail > 0 {
					ldata[base+(1+nfull)*cnt+i] = le64(s[first+8*nfull:])
				}
			}
		}
	}
	ldata = append(ldata, 0, 0, 0, 0)

	// targets as V values: table + two bitmaps
	tsize := uint64(1)
	for tsize < uint64(len(targets))*4 {
		tsize <<= 1
	}
	tmask := tsize - 1
	table := make([]uint64, tsize)
	// first bitmap: about 32 bits per target, 2^15 to 2^24 bits (measured on a Ryzen 7 PRO 5850U: 300 targets
	// 15 beats 21; 30k: 21 beats 19; 330k: 23-24 beat 21 by 15%, 25 is slower again)
	auto := bits.Len64(uint64(len(targets))*32 - 1)
	if auto < 15 {
		auto = 15
	}
	if auto > 24 {
		auto = 24
	}
	// CPUPROD_LBITS: 6..32. The kernel takes the bit within a word from the value's low 6 bits, so a bitmap of fewer
	// than 2^6 bits misses hits; the bitmap is held twice (Go and C copies), 2^32 bits = 512 MB each, and at 64 bits
	// the mask would wrap to a one-word bitmap.
	lbits := uint(auto)
	if s := os.Getenv("CPUPROD_LBITS"); s != "" {
		v, err := strconv.Atoi(s)
		if err != nil || v < 6 || v > 32 {
			fail(fmt.Sprintf("CPUPROD_LBITS=%q: bits of the first bitmap must be 6..32", s))
		}
		lbits = uint(v)
	}
	lmask := uint64(1)<<lbits - 1
	useGBM := os.Getenv("CPUPROD_GBM") != "0"
	bitmap := make([]uint64, (uint64(1)<<lbits)/64+1)
	gbitmap := make([]uint64, 1<<21) // 2^27 bits
	for t := range targets {
		v := preLast(t)
		slot := (v ^ (v >> 29)) & tmask
		for table[slot] != 0 {
			slot = (slot + 1) & tmask
		}
		table[slot] = v
		b := v & lmask
		bitmap[b>>6] |= 1 << (b & 63)
		gb := (v >> 20) & 0x7ffffff
		gbitmap[gb>>6] |= 1 << (gb & 63)
	}
	threads := envInt("CPUPROD_THREADS", runtime.NumCPU())
	cands := float64(total) * float64(len(last))
	fmt.Fprintf(os.Stderr, "cpuprod: %d parts, %.3fG candidates, %d targets, %d length groups in the last part, %d threads\n",
		len(os.Args)-3, cands/1e9, len(targets), len(gstart), threads)

	nprefix := len(prefix)
	if nprefix > 16 {
		fail("at most 17 parts")
	}
	if len(pstart) == 0 {
		pstart, pcount = []uint32{0}, []uint32{1}
	}
	// the kernel's inputs live in C memory (cgo may not keep Go pointers inside a C struct)
	ctx := (*C.cp_ctx)(C.calloc(1, C.size_t(unsafe.Sizeof(C.cp_ctx{}))))
	ctx.words = (*C.uint64_t)(cArr(words))
	ctx.woff = (*C.uint32_t)(cArr(append(woff, 0)))
	ctx.slen = (*C.uint8_t)(cArr(append(slen, 0)))
	ctx.pstart = (*C.uint32_t)(cArr(pstart))
	ctx.pcount = (*C.uint32_t)(cArr(pcount))
	ctx.nprefix = C.int32_t(nprefix)
	ctx.gstart = (*C.uint32_t)(cArr(gstart))
	ctx.gcount = (*C.uint32_t)(cArr(gcount))
	ctx.glen = (*C.uint32_t)(cArr(glen))
	ctx.ngroups = C.int32_t(len(gstart))
	ctx.ldata = (*C.uint64_t)(cArr(ldata))
	ctx.lbase = (*C.uint32_t)(cArr(lbase))
	ctx.lmeta = (*C.uint32_t)(cArr(lmeta))
	ctx.table = (*C.uint64_t)(cArr(table))
	ctx.tmask = C.uint64_t(tmask)
	ctx.bitmap = (*C.uint64_t)(cArr(bitmap))
	ctx.lmask = C.uint64_t(lmask)
	ctx.gbitmap = (*C.uint64_t)(cArr(gbitmap))
	if useGBM {
		ctx.use_gbm = 1
	}
	// first-bitmap test in the AVX2 path: tested directly per vector. Measured on a Ryzen 7 PRO 5850U: a gather
	// is 15-20% slower, and prefetching in batches is 5-25% slower at every bitmap size (the core already overlaps the
	// misses). CPUPROD_FILTER=direct|gather|prefetch keeps the other two for other CPUs.
	fmode := "direct"
	if v := os.Getenv("CPUPROD_FILTER"); v != "" {
		fmode = v
	}
	switch fmode {
	case "direct":
	case "gather":
		ctx.filter_mode = 1
	case "prefetch":
		ctx.filter_mode = 2
	default:
		fail("CPUPROD_FILTER must be direct, gather or prefetch")
	}
	allow := C.int(1)
	if os.Getenv("CPUPROD_AVX2") == "0" {
		allow = 0
	}
	avx2 := C.cpuprod_init(ctx, allow) != 0
	fmt.Fprintf(os.Stderr, "cpuprod: AVX2 %v, first bitmap 2^%d bits (%s)\n", avx2, lbits, fmode)

	var next uint64
	var mu sync.Mutex
	var hits []hit
	// prefixes per grab: about 2M candidates
	grab := uint64(2_000_000/len(last)) + 1
	const maxHits = 1 << 14
	start := time.Now()
	var wg sync.WaitGroup
	for w := 0; w < threads; w++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			bufCap := maxHits
			buf := (*C.cp_hit)(C.malloc(C.size_t(bufCap) * C.size_t(unsafe.Sizeof(C.cp_hit{}))))
			defer func() { C.free(unsafe.Pointer(buf)) }()
			var local []hit
			for {
				p0 := atomic.AddUint64(&next, grab) - grab
				if p0 >= total {
					break
				}
				p1 := p0 + grab
				if p1 > total {
					p1 = total
				}
				n := int(C.cpuprod_run(ctx, C.uint64_t(p0), C.uint64_t(p1), buf, C.int(bufCap)))
				if n > bufCap {
					// more hits than the buffer holds: grow it and redo this chunk (the run is deterministic), so
					// nothing is lost
					C.free(unsafe.Pointer(buf))
					bufCap = n
					buf = (*C.cp_hit)(C.malloc(C.size_t(bufCap) * C.size_t(unsafe.Sizeof(C.cp_hit{}))))
					if buf == nil {
						fail(fmt.Sprintf("out of memory for %d hits in one chunk", n))
					}
					n = int(C.cpuprod_run(ctx, C.uint64_t(p0), C.uint64_t(p1), buf, C.int(bufCap)))
				}
				for _, h := range unsafe.Slice(buf, n) {
					local = append(local, hit{uint64(h.p), uint32(h.l)})
				}
			}
			mu.Lock()
			hits = append(hits, local...)
			mu.Unlock()
		}()
	}
	wg.Wait()

	out, err := os.OpenFile(os.Args[2], os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	if err != nil {
		fail(err)
	}
	defer out.Close()
	found := 0
	seen := map[uint64]bool{}
	idx := make([]int, nprefix)
	for _, ht := range hits {
		q := ht.p
		for p := nprefix - 1; p >= 0; p-- {
			c := uint64(len(prefix[p]))
			idx[p] = int(q % c)
			q /= c
		}
		var sb strings.Builder
		for p := range prefix {
			sb.WriteString(prefix[p][idx[p]])
		}
		sb.WriteString(lastSorted[ht.l])
		name := sb.String()
		h := murmur64([]byte(name))
		if kind, ok := targets[h]; ok && !seen[h] {
			seen[h] = true
			fmt.Fprintf(out, "%s\t%016x\t%s\n", kind, h, name)
			fmt.Printf("%s\t%016x\t%s\n", kind, h, name)
			found++
		}
	}
	el := time.Since(start)
	fmt.Fprintf(os.Stderr, "cpuprod: done %s, %.2f GH/s, %d hits\n", el.Round(time.Millisecond), cands/el.Seconds()/1e9, found)
}

// cArr copies a slice into C memory (never freed: it lives as long as the process).
func cArr[T any](s []T) unsafe.Pointer {
	var z T
	n := len(s)
	if n == 0 {
		n = 1
	}
	p := C.calloc(C.size_t(n), C.size_t(unsafe.Sizeof(z)))
	copy(unsafe.Slice((*T)(p), n), s)
	return p
}
