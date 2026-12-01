// gpumitm: GPU (CUDA) meet-in-the-middle MurmurHash64A (seed 0) cracker for products of word lists.
//
//	gpumitm [-split K] [-vram GB] [-load F] [-filter BITS] <targets.tsv> <out.tsv> <part1.txt> ... <partN.txt>
//
// Same candidates and part-file format as gpuprod / namehash product (`<empty>` = empty string). The parts are split
// into a prefix product A = parts[0:K] (forward, one GPU thread per prefix) and a suffix product S = parts[K:]
// (backward, table in VRAM). Default K = N-1. tools/mitm is the same method on the CPU. The math:
//
//	forward : h_j = state after A's j = a/8 full blocks, from h0 = (a+s)*m; pending bytes t (r = a%8)
//	backward: Y = h_j ^ mixk(t | S[:8-r] << 8r), computed from the target by undoing the finalizer, the tail and the
//	          blocks of S[8-r:]; if S fits in the pending block (s < 8-r): Y = unfinal(T)*m^-1 = h_j ^ (t | S << 8r)
//
// The table (built on the GPU with atomic compare-and-swap) holds Y for every (target, alignment, suffix). Each prefix
// thread computes h_j once per suffix length s and probes one key per distinct first chunk of the suffixes of that
// length (collected on the host by streaming S once). A hit names the prefix and the (s, r, chunk); the host rebuilds
// the matching candidates and verifies them with a full hash. If targets x alignments x suffixes exceeds the VRAM
// budget, the suffix product is processed in batches (by its first part).
//
// Speed. A probe of the table is a read from the GPU's main memory, and that is what limits the forward pass (about
// 7 billion probes a second on an RTX 4090 for any table over ~100 MB, against 33 billion for a table that fits its
// cache). So a 32 MB bitmap sits in front of the table (-filter BITS: 2^BITS bits, 10..36, 0 = none; kernel.cu): one
// or two bits per entry, and a probe whose bits are not set never reaches the table. It is used while it rejects
// enough probes to pay for itself (the tool prints the share that goes on to the table). Matches are resolved by a
// second CPU thread while the GPU goes on. The last lines give the time per phase and the CPU time.
//
// Best with few targets and suffix products whose members share their first chunk. The gain over brute force is
// printed before the run: |S| / (distinct (length, chunk) pairs per alignment).
//
// Output: names that are members of the product go to out.tsv (kind<TAB>hash<TAB>name, appended) and to stdout.
// GPU matches that are not product members ("cross-suffix" preimages) and matches nothing explains ("unresolved")
// go to <out.tsv>.cross.tsv for review by hand, never to out.tsv (see verifyHits). If the run stops on an error, the
// matches already queued for the resolving thread are resolved and written first.
//
// Part lines over 200 bytes are skipped (counted in a warning). The sum of each prefix part's longest line must be at
// most 248 bytes (the kernel packs a prefix into 31 words), else the run stops with an error. A name that ends on a
// block boundary with an empty suffix is found too (the table holds one extra entry per target for it).
//
// Environment:
//
//	GPUMITM_REST=every,pause   after every `every` seconds of running, sleep `pause` seconds; checked between suffix
//	                           batches (default: unset, no pauses; a malformed value is an error)
//	CUDA_SCHED=auto|spin|yield|block   how the host thread waits for the GPU (tools/cuda; default auto)
//
// Build: go build -o gpumitm.exe .   (pure Go; the kernel code is kernel.cu, compiled to kernel.ptx by
// tools/cuda/mkptx.py and embedded). Runs on NVIDIA GPUs through the CUDA driver.
package main

import (
	"bufio"
	_ "embed"
	"flag"
	"fmt"
	"math"
	"math/bits"
	"os"
	"sort"
	"strconv"
	"strings"
	"sync/atomic"
	"syscall"
	"time"

	"stingray/cuda"
)

const (
	M    = 0xc6a4a7935bd1e995
	MINV = 0x5f7a0ea7e59b19bd
	R    = 47
)

func mixk(k uint64) uint64 { k *= M; k ^= k >> R; k *= M; return k }
func unxs(x uint64) uint64 { return x ^ (x >> R) }
func le64(b []byte) uint64 {
	var w uint64
	for i := 0; i < 8 && i < len(b); i++ {
		w |= uint64(b[i]) << (8 * i)
	}
	return w
}
func murmur64(b []byte) uint64 {
	h := uint64(len(b)) * M
	n := len(b) / 8
	for i := 0; i < n; i++ {
		h ^= mixk(le64(b[i*8:]))
		h *= M
	}
	if t := b[n*8:]; len(t) > 0 {
		h ^= le64(t)
		h *= M
	}
	h ^= h >> R
	h *= M
	h ^= h >> R
	return h
}

// onFatal, once set, runs before a fatal error exits (it writes the matches still queued for the resolving thread).
var onFatal func()

func fail(e any) {
	fmt.Fprintln(os.Stderr, "gpumitm:", e)
	if f := onFatal; f != nil {
		onFatal = nil
		f()
	}
	os.Exit(1)
}

func readParts(path string) []string {
	f, err := os.Open(path)
	if err != nil {
		fail(err)
	}
	defer f.Close()
	var out []string
	long := 0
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
		if len(l) > 200 {
			long++
			continue
		}
		out = append(out, l)
	}
	if err := sc.Err(); err != nil {
		fail(fmt.Errorf("%s: %w", path, err))
	}
	if long > 0 {
		fmt.Fprintf(os.Stderr, "gpumitm: warning: %s: %d lines over 200 bytes skipped\n", path, long)
	}
	if len(out) == 0 {
		fail("empty part file " + path)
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
		if v, err := strconv.ParseUint(hx, 16, 64); err == nil && v != 0 {
			t[v] = kind
		}
	}
	if err := sc.Err(); err != nil {
		fail(fmt.Errorf("%s: %w", path, err))
	}
	return t
}

func product(parts [][]string, fn func(string) bool) {
	idx := make([]int, len(parts))
	var sb strings.Builder
	for {
		sb.Reset()
		for i, p := range parts {
			sb.WriteString(p[idx[i]])
		}
		if !fn(sb.String()) {
			return
		}
		i := len(parts) - 1
		for ; i >= 0; i-- {
			idx[i]++
			if idx[i] < len(parts[i]) {
				break
			}
			idx[i] = 0
		}
		if i < 0 {
			return
		}
	}
}

// productRange calls fn for the members [start, start+n) of the product (same order as product: last part fastest),
// decoding the start index directly instead of streaming from member 0.
func productRange(parts [][]string, start, n uint64, fn func(string)) {
	idx := make([]int, len(parts))
	q := start
	for p := len(parts) - 1; p >= 0; p-- {
		c := uint64(len(parts[p]))
		idx[p] = int(q % c)
		q /= c
	}
	var sb strings.Builder
	for k := uint64(0); k < n; k++ {
		sb.Reset()
		for i, p := range parts {
			sb.WriteString(p[idx[i]])
		}
		fn(sb.String())
		for i := len(parts) - 1; i >= 0; i-- {
			idx[i]++
			if idx[i] < len(parts[i]) {
				break
			}
			idx[i] = 0
		}
	}
}

// hitRec is one GPU table match: prefix A and the probed (length, first chunk) entry.
type hitRec struct {
	A string
	c ck
}

type verifyStats struct {
	matches, found, repeat, cross, unresolved int
	dt                                        time.Duration
}

func (s *verifyStats) add(o verifyStats) {
	s.matches += o.matches
	s.found += o.found
	s.repeat += o.repeat
	s.cross += o.cross
	s.unresolved += o.unresolved
	s.dt += o.dt
}

// verifyHits resolves all GPU matches of one forward launch with ONE pass over this batch's suffixes.
//
// A match means murmur(A + chunk + tail) == target, where tail is the part after the first 8-r' bytes of SOME
// suffix x of the batch (any alignment r', so x may be longer or shorter than the probed length s; the backward
// state does not depend on x's length) and len(A + chunk + tail) = a + s. The table does not record which suffix.
// Usually x is the product member itself (len s, starts with chunk): written to out.tsv. Otherwise A + chunk + tail
// is a full 64-bit preimage that may not be a member of the product ("cross-suffix"); if not seen before in this run,
// it goes only to the side file for review: over a whole run about one such match is expected by chance (prefixes x
// chunks x tails x targets / 2^64) and it reads like a plausible word salad. A repeat (name already found this run,
// e.g. the same name reached by another split of its words) is only counted. Matches nothing explains: "unresolved";
// these are chance 64-bit equalities between a probe and a table entry whose lengths don't line up (about
// probes x table entries / 2^64 per run, ~9 on a 1e16 LUT job), not name candidates.
func verifyHits(hs []hitRec, suf [][]string, sbase, n uint64, targets map[uint64]string, seen map[string]int,
	batchNo uint64, out, side *os.File) verifyStats {
	t0 := time.Now()
	st := verifyStats{matches: len(hs)}
	const (
		clsNone = iota
		clsRepeat
		clsCross
		clsNew
	)
	cls := make([]int, len(hs)) // best outcome per match
	// seen: 1 = logged to the side file as cross-suffix, 2 = written to out.tsv. A name can be reached through a
	// non-member split in an earlier batch than the batch where it is a real product member, so a side-file name is
	// still written to out.tsv when a later batch finds it as a member.
	report := func(i int, name string, h uint64, cross bool) {
		c := clsRepeat
		kind := targets[h]
		switch {
		case seen[name] == 2:
		case !cross:
			seen[name] = 2
			c = clsNew
			fmt.Fprintf(out, "%s\t%016x\t%s\n", kind, h, name)
			fmt.Printf("%s\t%016x\t%s\n", kind, h, name)
		case seen[name] == 0:
			seen[name] = 1
			c = clsCross
			fmt.Fprintf(side, "cross\t%s\t%016x\t%s\tbatch %d\n", kind, h, name, batchNo)
			fmt.Fprintf(os.Stderr, "gpumitm: cross-suffix preimage (not merged): %016x %s\n", h, name)
		}
		if c > cls[i] {
			cls[i] = c
		}
	}
	chunkBytes := func(c ck, k int) []byte {
		b := make([]byte, k)
		for i := 0; i < k; i++ {
			b[i] = byte(c.v >> (8 * i))
		}
		return b
	}
	// short entries: the whole suffix is the chunk, no scan needed
	byTail := map[int][]int{} // tail length (s - (8-r)) -> matches
	maxTail := 0
	for i, h := range hs {
		if h.c.short {
			name := h.A + string(chunkBytes(h.c, int(h.c.s)))
			if hv := murmur64([]byte(name)); targets[hv] != "" {
				report(i, name, hv, false)
			}
			continue
		}
		tl := int(h.c.s) - (8 - len(h.A)%8)
		byTail[tl] = append(byTail[tl], i)
		if tl > maxTail {
			maxTail = tl
		}
	}
	if len(byTail) > 0 {
		heads := make([][]byte, len(hs))
		for _, l := range byTail {
			for _, i := range l {
				heads[i] = append([]byte(hs[i].A), chunkBytes(hs[i].c, 8-len(hs[i].A)%8)...)
			}
		}
		type cand struct {
			i    int
			name string
		}
		type candInfo struct {
			h      uint64
			member bool
		}
		cands := map[cand]candInfo{}
		var buf []byte
		productRange(suf, sbase, n, func(x string) {
			L := len(x)
			// x contributes its tail after its first 8-r' bytes (r' = any alignment): tail lengths L-8 .. L-1
			for tl := L - 8; tl <= L-1 && tl <= maxTail; tl++ {
				if tl < 0 {
					continue
				}
				l, ok := byTail[tl]
				if !ok {
					continue
				}
				for _, i := range l {
					buf = append(append(buf[:0], heads[i]...), x[L-tl:]...)
					hv := murmur64(buf)
					if targets[hv] == "" {
						continue
					}
					k := 8 - len(hs[i].A)%8
					member := L == int(hs[i].c.s) && le64([]byte(x[:k])) == hs[i].c.v
					key := cand{i, string(buf)}
					if old, ok := cands[key]; !ok || (member && !old.member) {
						cands[key] = candInfo{hv, member || (ok && old.member)}
					}
				}
			}
		})
		// decide after the whole pass: a name is a product member if ANY split of it is one
		keys := make([]cand, 0, len(cands))
		for k := range cands {
			keys = append(keys, k)
		}
		sort.Slice(keys, func(a, b int) bool { return keys[a].name < keys[b].name })
		isMember := map[string]bool{}
		for _, k := range keys {
			if cands[k].member {
				isMember[k.name] = true
			}
		}
		for _, k := range keys {
			report(k.i, k.name, cands[k].h, !isMember[k.name])
		}
	}
	for i, h := range hs {
		switch cls[i] {
		case clsNew:
			st.found++
		case clsCross:
			st.cross++
		case clsRepeat:
			st.repeat++
		default:
			st.unresolved++
			fmt.Fprintf(side, "unresolved\tbatch %d\t%q\tr=%d\ts=%d\tshort=%v\tchunk=%016x\n",
				batchNo, h.A, len(h.A)%8, h.c.s, h.c.short, h.c.v)
		}
	}
	st.dt = time.Since(t0)
	return st
}

// packed part lists for the GPU: bytes, per-string offset/length, per-part start/count
type packed struct {
	bytes        []byte
	off          []uint32
	ln           []uint8
	start, count []uint32
}

func pack(parts [][]string) packed {
	var p packed
	for _, ps := range parts {
		p.start = append(p.start, uint32(len(p.off)))
		p.count = append(p.count, uint32(len(ps)))
		for _, s := range ps {
			p.off = append(p.off, uint32(len(p.bytes)))
			p.ln = append(p.ln, uint8(len(s)))
			p.bytes = append(p.bytes, s...)
		}
	}
	if len(p.bytes) == 0 {
		p.bytes = []byte{0}
	}
	return p
}

//go:embed kernel.ptx
var kernelPTX []byte

type ck struct {
	s     uint8
	short bool
	v     uint64
}

func main() {
	split := flag.Int("split", -1, "number of prefix parts (default: all but the last)")
	vram := flag.Float64("vram", 6, "GB of VRAM for the table")
	filter := flag.Int("filter", 28, "log2 of the bits in the filter in front of the table, 10..36 (28 = 32 MB, sized for the cache of an RTX 4090; 0 = no filter)")
	load := flag.Float64("load", 0.5, "table load factor (4-slot buckets; up to ~0.8 is fine)")
	flag.Parse()
	args := flag.Args()
	if len(args) < 4 {
		fmt.Fprintln(os.Stderr, "usage: gpumitm [-split K] [-vram GB] [-load F] [-filter BITS] <targets.tsv> <out.tsv> <part1> ... <partN>")
		os.Exit(2)
	}
	if *filter != 0 && (*filter < 10 || *filter > 36) {
		fail(fmt.Sprintf("-filter %d: want 10..36 bits, or 0 for no filter", *filter))
	}
	// GPUMITM_REST="every,pause"
	var restEvery, restPause float64
	restName := "GPUMITM_REST"
	rest := os.Getenv(restName)
	if rest != "" {
		rv := strings.Split(rest, ",")
		var e1, e2 error
		if len(rv) == 2 {
			restEvery, e1 = strconv.ParseFloat(strings.TrimSpace(rv[0]), 64)
			restPause, e2 = strconv.ParseFloat(strings.TrimSpace(rv[1]), 64)
		}
		if len(rv) != 2 || e1 != nil || e2 != nil || restEvery < 0 || restPause < 0 {
			fail(fmt.Sprintf("%s=%q: want every,pause in seconds, e.g. 120,30", restName, rest))
		}
	}
	targets := readTargets(args[0])
	if len(targets) == 0 {
		fail("no 64-bit targets")
	}
	var parts [][]string
	for _, p := range args[2:] {
		parts = append(parts, readParts(p))
	}
	K := *split
	if K < 0 {
		K = len(parts) - 1
	}
	if K < 1 || K >= len(parts) || K > 12 || len(parts)-K > 12 {
		fail("bad split (each side 1..12 parts)")
	}
	if !(*load > 0 && *load <= 0.9) {
		fail("-load must be above 0 and at most 0.9 (the GPU insert loops forever on a full table)")
	}
	pre, suf := parts[:K], parts[K:]
	// the forward kernel packs a prefix into 31 words: longer prefixes would be cut off and silently missed
	maxPre := 0
	for _, p := range pre {
		m := 0
		for _, w := range p {
			if len(w) > m {
				m = len(w)
			}
		}
		maxPre += m
	}
	if maxPre > 248 {
		fail(fmt.Sprintf("the prefix parts' longest lines add up to %d bytes; the GPU kernel handles at most 248", maxPre))
	}
	nA, nS := uint64(1), uint64(1)
	for _, p := range pre {
		hi, lo := bits.Mul64(nA, uint64(len(p)))
		if hi != 0 {
			fail("prefix product too large")
		}
		nA = lo
	}
	for _, p := range suf {
		hi, lo := bits.Mul64(nS, uint64(len(p)))
		if hi != 0 {
			fail("suffix product too large")
		}
		nS = lo
	}
	// alignments present among prefixes
	alig := map[int]bool{0: true}
	for _, p := range pre {
		nx := map[int]bool{}
		for a := range alig {
			for _, w := range p {
				nx[(a+len(w))%8] = true
			}
		}
		alig = nx
	}
	var rs []uint32
	for r := range alig {
		rs = append(rs, uint32(r))
	}
	sort.Slice(rs, func(i, j int) bool { return rs[i] < rs[j] })

	// distinct (length, chunk) per alignment, without enumerating S: a chunk only depends on the leading parts until
	// 8 bytes are covered; the total length is that plus any length of the remaining parts (a small set, by DP).
	t0 := time.Now()
	cset := make([]map[ck]bool, 8)
	for _, r := range rs {
		cset[r] = map[ck]bool{}
	}
	tailLens := make([]map[int]bool, len(suf)+1)
	tailLens[len(suf)] = map[int]bool{0: true}
	for i := len(suf) - 1; i >= 0; i-- {
		m := map[int]bool{}
		for _, w := range suf[i] {
			for x := range tailLens[i+1] {
				m[len(w)+x] = true
			}
		}
		tailLens[i] = m
	}
	tooLong := false
	var rec func(i int, head string)
	rec = func(i int, head string) {
		if len(head) >= 8 || i == len(suf) {
			for x := range tailLens[i] {
				s := len(head) + x
				if s > 250 { // lengths are stored in a byte; GPU buffers are 256 bytes
					if !tooLong {
						tooLong = true
						fmt.Fprintln(os.Stderr, "gpumitm: warning: suffixes longer than 250 bytes are not searched")
					}
					continue
				}
				for _, r := range rs {
					n := 8 - int(r)
					if s < n { // only reachable when i == len(suf): head is the whole suffix
						cset[r][ck{uint8(s), true, le64([]byte(head))}] = true
					} else {
						cset[r][ck{uint8(s), false, le64([]byte(head[:n]))}] = true
					}
				}
			}
			return
		}
		for _, w := range suf[i] {
			rec(i+1, head+w)
		}
	}
	rec(0, "")
	var ckv []uint64
	var cks, cksh []uint8
	rstart := make([]uint32, 9)
	var ckList []ck
	probes := 0
	for r := 0; r < 8; r++ {
		rstart[r] = uint32(len(ckv))
		if cset[r] == nil {
			continue
		}
		var l []ck
		for c := range cset[r] {
			l = append(l, c)
		}
		sort.Slice(l, func(i, j int) bool { return l[i].s < l[j].s })
		for _, c := range l {
			ckv = append(ckv, c.v)
			cks = append(cks, c.s)
			if c.short {
				cksh = append(cksh, 1)
			} else {
				cksh = append(cksh, 0)
			}
			ckList = append(ckList, c)
		}
		probes += len(l)
	}
	rstart[8] = uint32(len(ckv))
	for r := 7; r >= 0; r-- { // empty alignments: zero-length ranges
		if cset[r] == nil {
			rstart[r] = rstart[r+1]
		}
	}
	perPrefix := float64(probes) / float64(len(rs))
	fmt.Fprintf(os.Stderr, "gpumitm: %.4gG candidates = %d prefixes x %d suffixes; %d targets; alignments %v\n",
		float64(nA)*float64(nS)/1e9, nA, nS, len(targets), rs)
	fmt.Fprintf(os.Stderr, "gpumitm: %.0f probes per prefix -> gain over brute force ~%.0fx (chunk scan %s)\n",
		perPrefix, float64(nS)/perPrefix, time.Since(t0).Round(time.Millisecond))

	// batches of the suffix product so the table fits
	slots := uint64(1)
	maxSlots := uint64(*vram * 1e9 / 8)
	for slots*2 <= maxSlots {
		slots <<= 1
	}
	perSuffix := uint64(len(targets)) * uint64(len(rs))
	maxSufPerBatch := uint64(float64(slots) * *load / float64(perSuffix)) // table load factor <= -load
	if maxSufPerBatch == 0 {
		fail("too many targets for the VRAM budget")
	}
	nb := (nS + maxSufPerBatch - 1) / maxSufPerBatch
	batch := (nS + nb - 1) / nb
	need := uint64(1)
	for float64(need)**load < float64(batch*perSuffix+2*uint64(len(targets))) {
		need <<= 1
	}
	if need < slots {
		slots = need
	}
	fmt.Fprintf(os.Stderr, "gpumitm: table %d slots (%.2f GB), %d suffix batch(es) of %d\n", slots, float64(slots)*8/1e9, nb, batch)

	// CUDA
	ctx, err := cuda.Open()
	if err != nil {
		fail(err)
	}
	defer ctx.Close()
	mod, err := ctx.Module(kernelPTX)
	if err != nil {
		fail(err)
	}
	kb, err := mod.Kernel("kbuild")
	if err != nil {
		fail(err)
	}
	kf, err := mod.Kernel("kfwd")
	if err != nil {
		fail(err)
	}
	ki, err := mod.Kernel("kinsert")
	if err != nil {
		fail(err)
	}
	mk := func(err error) {
		if err != nil {
			fail(err)
		}
	}
	ps, ss := pack(pre), pack(suf)
	bPb, err := cuda.NewBuffer(ctx, ps.bytes, true)
	mk(err)
	bPo, err := cuda.NewBuffer(ctx, ps.off, true)
	mk(err)
	bPl, err := cuda.NewBuffer(ctx, ps.ln, true)
	mk(err)
	bPs, err := cuda.NewBuffer(ctx, ps.start, true)
	mk(err)
	bPc, err := cuda.NewBuffer(ctx, ps.count, true)
	mk(err)
	bSb, err := cuda.NewBuffer(ctx, ss.bytes, true)
	mk(err)
	bSo, err := cuda.NewBuffer(ctx, ss.off, true)
	mk(err)
	bSl, err := cuda.NewBuffer(ctx, ss.ln, true)
	mk(err)
	bSs, err := cuda.NewBuffer(ctx, ss.start, true)
	mk(err)
	bSc, err := cuda.NewBuffer(ctx, ss.count, true)
	mk(err)
	var x0 []uint64
	for T := range targets {
		x0 = append(x0, unxs(unxs(T)*MINV))
	}
	bX0, err := cuda.NewBuffer(ctx, x0, true)
	mk(err)
	bRs, err := cuda.NewBuffer(ctx, rs, true)
	mk(err)
	if len(ckv) == 0 {
		fail("no suffix chunks")
	}
	bCv, err := cuda.NewBuffer(ctx, ckv, true)
	mk(err)
	bCs, err := cuda.NewBuffer(ctx, cks, true)
	mk(err)
	bCh, err := cuda.NewBuffer(ctx, cksh, true)
	mk(err)
	bRst, err := cuda.NewBuffer(ctx, rstart, true)
	mk(err)
	bTab, err := cuda.Alloc[uint64](ctx, int(slots)) // device only: the table has no host copy
	mk(err)
	// the filter in front of the table (see kernel.cu): 2^fb bits, fk bits per entry
	// It pays while it rejects enough probes: a filter probe costs about a fifth of a table probe (33 against 7
	// billion per second on an RTX 4090), so it is switched off when over ~80% of the probes would pass. Two bits
	// per entry reject more than one while the bitmap is sparse.
	fb, fk := uint64(*filter), uint32(1)
	entries := float64(batch*perSuffix + 2*uint64(len(targets)))
	if fb < 10 || fb > 36 || entries > 1.6*float64(uint64(1)<<fb) {
		fk, fb = 0, 5
	} else if entries < 0.55*float64(uint64(1)<<fb) {
		fk = 2
	}
	if fk > 0 {
		pass := 1 - math.Exp(-entries/float64(uint64(1)<<fb))
		if fk == 2 {
			pass = math.Pow(1-math.Exp(-2*entries/float64(uint64(1)<<fb)), 2)
		}
		fmt.Fprintf(os.Stderr, "gpumitm: filter of %d MB in front of the table: about %.0f%% of the probes go on to the table\n",
			(uint64(1)<<fb)>>23, 100*pass)
	}
	fsh := uint32(64 - (fb - 5))
	bFlt, err := cuda.Alloc[uint32](ctx, 1<<(fb-5))
	mk(err)
	const maxHits = 1 << 16
	// Threads per block of the forward kernel. Measured on an RTX 4090 with the filter on: 512 is 2-8% faster than 64.
	// A block has 65,536 registers to share and the driver decides how many a thread gets: 1024 threads may not
	// launch, so a refused launch is tried again with half the block.
	fwdBlock := uint64(512)
	bN, err := cuda.NewBuffer(ctx, make([]uint32, 1), true)
	mk(err)
	bHp, err := cuda.NewBuffer(ctx, make([]uint64, maxHits), false)
	mk(err)
	bHc, err := cuda.NewBuffer(ctx, make([]uint32, maxHits), false)
	mk(err)
	out, err := os.OpenFile(args[1], os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	if err != nil {
		fail(err)
	}
	defer out.Close()
	// GPU matches that no real suffix of the batch explains go to a side file, never to out.tsv (see verifyHits)
	sidePath := args[1] + ".cross.tsv"
	sideF, err := os.OpenFile(sidePath, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	if err != nil {
		fail(err)
	}
	defer sideF.Close()
	side := sideF
	var tClear, tBuild, tGPU time.Duration // where the time went: clearing the table, building it, forward launches
	nLaunch := 0
	var tVerifyWait time.Duration // how long the run waited at its end for matches still being resolved

	// Matches are resolved on a second CPU thread while the GPU goes on (resolving one launch's matches is a pass over
	// that batch's suffixes on the CPU: 0.1-0.3 s the GPU would otherwise sit idle for). The thread needs only host data
	// (the batch's suffix range), so it may still be on batch k while the GPU is on batch k+1; its "GPU matches" line
	// for a batch is printed when that batch's matches are all resolved. One launch at a time and in launch order, so
	// the files get the same lines in the same order as resolving them in line.
	type vjob struct {
		batchNo, sbase, n uint64
		hs                []hitRec
		end               bool // no more matches from this batch: print its line
	}
	var found atomic.Int64 // names written to out.tsv
	var tot verifyStats    // owned by the resolving thread until vdone
	var tVerify time.Duration
	seen := map[string]int{}
	vch := make(chan vjob, 64)
	vdone := make(chan struct{})
	go func() {
		var bst verifyStats
		for j := range vch {
			if !j.end {
				st := verifyHits(j.hs, suf, j.sbase, j.n, targets, seen, j.batchNo, out, side)
				found.Add(int64(st.found))
				bst.add(st)
				continue
			}
			if bst.matches > 0 {
				fmt.Fprintf(os.Stderr, "gpumitm: batch %d/%d: %d GPU matches: %d new, %d repeat, %d cross-suffix, %d unresolved (verify %s)\n",
					j.batchNo, nb, bst.matches, bst.found, bst.repeat, bst.cross, bst.unresolved, bst.dt.Round(time.Millisecond))
				tot.add(bst)
			}
			tVerify += bst.dt
			bst = verifyStats{}
		}
		if bst.matches > 0 { // only after a fatal error: the batch had no end
			fmt.Fprintf(os.Stderr, "gpumitm: unfinished batch: %d GPU matches: %d new, %d repeat, %d cross-suffix, %d unresolved\n",
				bst.matches, bst.found, bst.repeat, bst.cross, bst.unresolved)
		}
		close(vdone)
	}()
	// A fatal error from here on (fail, on the main goroutine) first lets the resolving thread finish the matches
	// already queued, so the names found before the error reach out.tsv.
	onFatal = func() {
		fmt.Fprintln(os.Stderr, "gpumitm: resolving the GPU matches already queued before exiting")
		close(vch)
		<-vdone
	}
	start := time.Now()
	lastRest := time.Now()
	idx := make([]int, len(pre))
	for bi := uint64(0); bi < nb; bi++ {
		sbase := bi * batch
		n := batch
		if sbase+n > nS {
			n = nS - sbase
		}
		// clear and build the table
		tz := time.Now()
		mk(bTab.Zero(0, int(slots)))
		mk(bFlt.Zero(0, 1<<(fb-5)))
		mk(ctx.Sync())
		tb := time.Now()
		tClear += tb.Sub(tz)
		var short []uint64 // short entries: Y = x0 * MINV
		for _, x := range x0 {
			short = append(short, x*MINV)
			// no tail at all (r = 0 and an empty suffix: the name ends on a block boundary): Y = h_j = x0
			short = append(short, x)
		}
		for off := uint64(0); off < n; {
			c := n - off
			if c > 1<<22 {
				c = 1 << 22
			}
			// argument sizes follow kbuild's parameters: uint32 for uint, uint64 for ulong
			mk(kb.Launch(c, 256, 0, bSb, bSo, bSl, bSs, bSc, uint32(len(suf)),
				bX0, uint32(len(x0)), bRs, uint32(len(rs)), bTab, slots/4-1, sbase+off, c, bFlt, fsh, fk))
			mk(ctx.Sync())
			off += c
		}
		insertShort(ctx, ki, bTab, slots, short, bFlt, fsh, fk) // short-case entries Y = x0 * MINV
		tBuild += time.Since(tb)
		fmt.Fprintf(os.Stderr, "gpumitm: batch %d/%d: table built (%d suffixes) in %s\n", bi+1, nb, n, time.Since(tb).Round(time.Millisecond))

		// forward pass
		chunk := uint64(1 << 14)
		tf := time.Now()
		lastRep := tf
		for base := uint64(0); base < nA; {
			c := chunk
			if base+c > nA {
				c = nA - base
			}
			bN.Items[0] = 0
			mk(bN.Write())
			t1 := time.Now()
			// argument sizes follow kfwd's parameters: uint32 for uint, uint64 for ulong
			err := kf.Launch(c, fwdBlock, 0, bPb, bPo, bPl, bPs, bPc, uint32(len(pre)),
				bCv, bCs, bCh, bRst, bTab, slots/4-1, bN, bHp, bHc, uint32(maxHits), base, nA, bFlt, fsh, fk)
			if err != nil && fwdBlock > 64 && strings.Contains(err.Error(), "OUT_OF_RESOURCES") {
				fwdBlock /= 2
				continue
			}
			mk(err)
			mk(ctx.Sync())
			dt := time.Since(t1)
			tGPU += dt
			nLaunch++
			mk(bN.Read())
			nh := int(bN.Items[0])
			if nh > maxHits && c > 1 {
				// more matches than the buffer holds (a huge target list): the same prefixes again, half at a time
				chunk = (c + 1) / 2
				continue
			}
			if nh > 0 {
				if nh > maxHits {
					fmt.Fprintf(os.Stderr, "gpumitm: warning: %d hits for one prefix, %d kept\n", nh, maxHits)
					nh = maxHits
				}
				mk(bHp.ReadN(0, nh))
				mk(bHc.ReadN(0, nh))
				hs := make([]hitRec, 0, nh)
				for i := 0; i < nh; i++ {
					q := bHp.Items[i]
					for p := len(pre) - 1; p >= 0; p-- {
						cnt := uint64(len(pre[p]))
						idx[p] = int(q % cnt)
						q /= cnt
					}
					var sb strings.Builder
					for p := range pre {
						sb.WriteString(pre[p][idx[p]])
					}
					hs = append(hs, hitRec{A: sb.String(), c: ckList[bHc.Items[i]]})
				}
				vch <- vjob{batchNo: bi + 1, sbase: sbase, n: n, hs: hs}
			}
			base += c
			if dt < 150*time.Millisecond && chunk < 1<<28 {
				chunk *= 2
			} else if dt > 600*time.Millisecond && chunk > 64 {
				chunk /= 2
			}
			if time.Since(lastRep) > 10*time.Second {
				el := time.Since(start).Seconds()
				doneC := (float64(bi)*float64(batch) + float64(n)*float64(base)/float64(nA)) * float64(nA)
				fmt.Fprintf(os.Stderr, "gpumitm: batch %d/%d %.1f%%  %.3g effective H/s  %d hits\n", bi+1, nb,
					100*float64(base)/float64(nA), doneC/el, found.Load())
				lastRep = time.Now()
			}
		}
		fmt.Fprintf(os.Stderr, "gpumitm: batch %d/%d forward %s\n", bi+1, nb, time.Since(tf).Round(time.Millisecond))
		vch <- vjob{batchNo: bi + 1, end: true}
		// GPUMITM_REST="120,30": after every 120 s of running, sleep 30 s (checked between batches)
		if restEvery > 0 && time.Since(lastRest).Seconds() >= restEvery && bi+1 < nb {
			fmt.Fprintf(os.Stderr, "gpumitm: rest %.0fs\n", restPause)
			time.Sleep(time.Duration(restPause * float64(time.Second)))
			lastRest = time.Now()
		}
	}
	tw := time.Now()
	onFatal = nil
	close(vch)
	<-vdone
	tVerifyWait += time.Since(tw)
	if tot.cross+tot.unresolved > 0 {
		fmt.Fprintf(os.Stderr, "gpumitm: %d cross-suffix and %d unresolved GPU matches logged to %s (not merged; review by hand)\n",
			tot.cross, tot.unresolved, sidePath)
	}
	fmt.Fprintf(os.Stderr, "gpumitm: time: clear %s, build %s, forward %s on the GPU in %d launches; resolving matches %s on a second thread (the run waited %s for it at the end); CPU time %s\n",
		tClear.Round(time.Millisecond), tBuild.Round(time.Millisecond), tGPU.Round(time.Millisecond), nLaunch, tVerify.Round(time.Millisecond),
		tVerifyWait.Round(time.Millisecond), cpuTime().Round(10*time.Millisecond))
	el := time.Since(start).Seconds()
	fmt.Fprintf(os.Stderr, "gpumitm: done %.1fs, %.3g effective H/s, %d hits\n", el, float64(nA)*float64(nS)/el, found.Load())
}

// insertShort inserts the per-target short-case entries (few) with a tiny kernel.
func insertShort(ctx *cuda.Ctx, k *cuda.Kernel, tab *cuda.Buffer[uint64], slots uint64, ys []uint64,
	flt *cuda.Buffer[uint32], fsh, fk uint32) {
	b, err := cuda.NewBuffer(ctx, ys, true)
	if err != nil {
		fail(err)
	}
	defer b.Release()
	if err := k.Launch(uint64(len(ys)), 64, 0, b, uint32(len(ys)), tab, slots/4-1, flt, fsh, fk); err != nil {
		fail(err)
	}
	if err := ctx.Sync(); err != nil {
		fail(err)
	}
}

// cpuTime is the CPU time this process has used so far (all threads, user + kernel). With the default CUDA_SCHED the
// thread that waits for the GPU spins, so about one core is busy for the whole run.
func cpuTime() time.Duration {
	var c, e, k, u syscall.Filetime
	h, err := syscall.GetCurrentProcess()
	if err != nil || syscall.GetProcessTimes(h, &c, &e, &k, &u) != nil {
		return 0
	}
	ticks := func(f syscall.Filetime) int64 { return int64(f.HighDateTime)<<32 | int64(f.LowDateTime) } // 100 ns each
	return time.Duration((ticks(k) + ticks(u)) * 100)
}
