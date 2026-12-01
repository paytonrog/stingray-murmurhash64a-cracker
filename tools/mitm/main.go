// mitm: meet-in-the-middle MurmurHash64A (seed 0) name cracker for products of word lists.
//
//	mitm [-split K] [-maxtable N] <targets.tsv> <out.tsv> <part1.txt> ... <partN.txt>
//
// Candidates are every concatenation of one line from each part file (`<empty>` = empty string), as in
// `namehash product` / gpuprod. The parts are split into a prefix product A = parts[0:K] (streamed, forward) and a
// suffix product S = parts[K:] (held in memory, backward). Default K = N-1.
//
// Every MurmurHash64A step is invertible (m is odd; x ^= x>>47 is its own inverse). For a prefix A (length a, j = a/8
// full blocks, r = a%8 pending bytes t) and a suffix S (length s), with B0 = the block that straddles the split
// (t | S[:8-r] << 8r):
//
//	forward : h_j = state after A's j full blocks, starting from h0 = (a+s)*m   (depends on s through the length)
//	backward: from the target T, undo the finalizer, the tail and S's later blocks:  Y = h_j ^ mixk(B0)
//	          (if S fits in the pending block, s < 8-r:  Y = h_j ^ (t | S << 8r), raw, no mixk)
//
// The table holds Y for every (target, alignment r, suffix S). For each prefix and each suffix length s the forward
// pass computes h_j once and probes one key per distinct first chunk S[:8-r] of that length; a hit names the prefix,
// s and the chunk, and the host re-hashes the matching suffixes to confirm. Cost ~ |A| * sum_s(distinct chunks) probes
// + |targets| * 8 * |S| table entries, instead of |A| * |S| hashes. Best with few targets (the table grows with
// targets x suffixes) and suffix products that share their first chunk (e.g. "_" + word + "_" + word + ending).
package main

import (
	"bufio"
	"flag"
	"fmt"
	"os"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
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

func fail(e any) { fmt.Fprintln(os.Stderr, "mitm:", e); os.Exit(1) }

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
		out = append(out, l)
	}
	if err := sc.Err(); err != nil {
		fail(fmt.Sprintf("%s: %v", path, err))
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
		fail(fmt.Sprintf("%s: %v", path, err))
	}
	return t
}

// product enumerates every concatenation (last part fastest).
func product(parts [][]string, fn func(string)) {
	idx := make([]int, len(parts))
	var sb strings.Builder
	for {
		sb.Reset()
		for i, p := range parts {
			sb.WriteString(p[idx[i]])
		}
		fn(sb.String())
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

// open-addressing set of uint64 keys (0 = empty; key 0 is remapped to 1, harmless: hits are re-verified)
type set struct {
	t    []uint64
	mask uint64
}

func newSet(n int) *set {
	sz := uint64(1)
	for sz < uint64(n)*2 {
		sz <<= 1
	}
	return &set{t: make([]uint64, sz), mask: sz - 1}
}
func slot(k uint64) uint64 { return k ^ (k >> 31) ^ (k >> 17) }
func (s *set) add(k uint64) {
	if k == 0 {
		k = 1
	}
	i := slot(k) & s.mask
	for s.t[i] != 0 {
		if s.t[i] == k {
			return
		}
		i = (i + 1) & s.mask
	}
	s.t[i] = k
}
func (s *set) has(k uint64) bool {
	if k == 0 {
		k = 1
	}
	i := slot(k) & s.mask
	for {
		v := s.t[i]
		if v == k {
			return true
		}
		if v == 0 {
			return false
		}
		i = (i + 1) & s.mask
	}
}

// per (suffix length s, alignment r): the distinct first chunks, each with its suffix indices
type chunkGroup struct {
	short  bool     // s < 8-r: the whole suffix sits in the pending block (chunk = whole suffix, exact)
	chunks []uint64 // distinct S[:8-r] (or whole S) as little-endian words
	sufs   [][]int32
}

func main() {
	split := flag.Int("split", -1, "number of prefix parts (default: all but the last)")
	maxTable := flag.Int("maxtable", 400_000_000, "max table entries (targets x alignments x suffixes)")
	flag.Parse()
	args := flag.Args()
	if len(args) < 4 {
		fmt.Fprintln(os.Stderr, "usage: mitm [-split K] [-maxtable N] <targets.tsv> <out.tsv> <part1> ... <partN>")
		os.Exit(2)
	}
	targets := readTargets(args[0])
	if len(targets) == 0 {
		fail("no 64-bit targets")
	}
	var parts [][]string
	for _, p := range args[2:] {
		parts = append(parts, readParts(p))
	}
	k := *split
	if k < 0 {
		k = len(parts) - 1
	}
	if k < 1 || k >= len(parts) {
		fail("split must leave at least one part on each side")
	}
	pre, suf := parts[:k], parts[k:]

	// suffixes in memory
	var S []string
	product(suf, func(s string) { S = append(S, s) })
	// prefix count and alignments present
	nA := 1.0
	alig := map[int]bool{0: true}
	for _, p := range pre {
		nA *= float64(len(p))
		next := map[int]bool{}
		for a := range alig {
			for _, w := range p {
				next[(a+len(w))%8] = true
			}
		}
		alig = next
	}
	var rs []int
	for r := range alig {
		rs = append(rs, r)
	}
	sort.Ints(rs)
	entries := len(targets) * len(rs) * len(S)
	if entries > *maxTable {
		fail(fmt.Sprintf("table would hold %d entries (> -maxtable %d): use fewer targets or a smaller suffix product", entries, *maxTable))
	}

	// lengths and chunk groups
	lens := map[int]bool{}
	for _, s := range S {
		lens[len(s)] = true
	}
	var slist []int
	for s := range lens {
		slist = append(slist, s)
	}
	sort.Ints(slist)
	groups := map[[2]int]*chunkGroup{} // (s, r)
	probes := 0.0
	for _, r := range rs {
		for _, s := range slist {
			g := &chunkGroup{short: s < 8-r}
			pos := map[uint64]int{}
			for i, x := range S {
				if len(x) != s {
					continue
				}
				var c uint64
				if g.short {
					c = le64([]byte(x))
				} else {
					c = le64([]byte(x[:8-r]))
				}
				j, ok := pos[c]
				if !ok {
					j = len(g.chunks)
					pos[c] = j
					g.chunks = append(g.chunks, c)
					g.sufs = append(g.sufs, nil)
				}
				g.sufs[j] = append(g.sufs[j], int32(i))
			}
			groups[[2]int{s, r}] = g
		}
	}
	for _, s := range slist {
		tot := 0
		for _, r := range rs {
			tot += len(groups[[2]int{s, r}].chunks)
		}
		probes += float64(tot) / float64(len(rs))
	}
	fmt.Fprintf(os.Stderr, "mitm: %.3gG candidates = %.3g prefixes x %d suffixes; %d targets, alignments %v, %d suffix lengths\n",
		nA*float64(len(S))/1e9, nA, len(S), len(targets), rs, len(slist))
	fmt.Fprintf(os.Stderr, "mitm: table %d entries; ~%.0f probes per prefix (gain over brute force ~%.0fx)\n",
		entries, probes, float64(len(S))/probes)

	// backward table
	t0 := time.Now()
	tab := newSet(entries + 2*len(targets))
	for T := range targets {
		x0 := unxs(unxs(T) * MINV) // state after the last multiply
		tab.add(x0 * MINV)         // short case: Y = h_j ^ (t | S << 8r)
		tab.add(x0)                // short case with no tail at all (r = 0, empty suffix): Y = h_j
		for _, r := range rs {
			for _, x := range S {
				s := len(x)
				if s < 8-r {
					continue
				}
				rest := []byte(x[8-r:])
				nb, tb := len(rest)/8, len(rest)%8
				h := x0
				if tb > 0 {
					h = (h * MINV) ^ le64(rest[nb*8:])
				}
				for b := nb - 1; b >= 0; b-- {
					h = (h * MINV) ^ mixk(le64(rest[b*8:]))
				}
				tab.add(h * MINV) // = h_j ^ mixk(B0)
			}
		}
	}
	fmt.Fprintf(os.Stderr, "mitm: table built in %s\n", time.Since(t0).Round(time.Millisecond))

	// forward pass over prefixes, parallel over the first prefix part
	out, err := os.OpenFile(args[1], os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	if err != nil {
		fail(err)
	}
	defer out.Close()
	var mu sync.Mutex
	var found, done atomic.Int64
	work := make(chan int, 1024)
	var wg sync.WaitGroup
	start := time.Now()
	check := func(name string) {
		h := murmur64([]byte(name))
		if kind, ok := targets[h]; ok {
			mu.Lock()
			fmt.Fprintf(out, "%s\t%016x\t%s\n", kind, h, name)
			fmt.Printf("%s\t%016x\t%s\n", kind, h, name)
			mu.Unlock()
			found.Add(1)
		}
	}
	worker := func() {
		defer wg.Done()
		rest := pre[1:]
		for i0 := range work {
			first := []string{pre[0][i0]}
			product(append([][]string{first}, rest...), func(A string) {
				a := len(A)
				r, j := a%8, a/8
				tb := le64([]byte(A[j*8:]))
				ab := []byte(A)
				for _, s := range slist {
					h := uint64(a+s) * M
					for b := 0; b < j; b++ {
						h ^= mixk(le64(ab[b*8:]))
						h *= M
					}
					g := groups[[2]int{s, r}]
					sh := uint(8 * r)
					for ci, c := range g.chunks {
						var key uint64
						if g.short {
							key = h ^ (tb | c<<sh)
						} else {
							key = h ^ mixk(tb|c<<sh)
						}
						if tab.has(key) {
							for _, si := range g.sufs[ci] {
								check(A + S[si])
							}
						}
					}
				}
				done.Add(1)
			})
		}
	}
	for w := 0; w < runtime.NumCPU(); w++ {
		wg.Add(1)
		go worker()
	}
	go func() {
		for range time.Tick(10 * time.Second) {
			d := float64(done.Load())
			el := time.Since(start).Seconds()
			fmt.Fprintf(os.Stderr, "mitm: %.1f%%  %.3g effective H/s  %d hits\n", 100*d/nA, d*float64(len(S))/el, found.Load())
		}
	}()
	for i := range pre[0] {
		work <- i
	}
	close(work)
	wg.Wait()
	el := time.Since(start).Seconds()
	fmt.Fprintf(os.Stderr, "mitm: done %.1fs, %.3g effective H/s, %d hits\n", el, nA*float64(len(S))/el, found.Load())
}
