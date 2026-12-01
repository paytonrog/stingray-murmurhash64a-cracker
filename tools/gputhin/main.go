// gputhin: GPU (CUDA) product-mode cracker for 32-bit "thin" hashes (thin32 = top 32 bits of MurmurHash64A seed 0),
// with double confirmation by a second 32-bit hash.
//
//	gputhin [-anynode] [-tmpl templates.txt] [-unconf unconf.tsv] <groups.tsv> <out.tsv> <part1> [part2 ...]
//	gputhin -single <targets.tsv> <out.tsv> <part1> [part2 ...]
//
// Every concatenation X of one line per part file (`<empty>` = empty string; longest list LAST; lines over 255 bytes
// (counted in a warning) and repeated lines are skipped; at most 13 parts) is hashed on the GPU; candidates whose
// thin32 is a target come back to the host, which re-hashes them and:
//
//   - group mode (default): groups.tsv lines `unit<TAB>primary thin32<TAB>node,node,...` (8-hex; the node list may
//     or may not contain the primary; groups with fewer than 2 distinct hashes are ignored). X counts only when
//     thin32(X) == a group's primary AND some derived string T(X) from the template list also hits ANOTHER node of the
//     same group (two independent 32-bit checks). -anynode: X may match any node of the group (primary or not).
//     Templates: one per line with `{}` for X (e.g. `g_{}_shadow`); default = the mesh/unit forms in
//     defaultTemplates below. Confirmed X is written as `thin32<TAB>hash<TAB>X<TAB>unit<TAB>T(X)`, and T(X) is written
//     as its own line too (`thin32<TAB>hash<TAB>T(X)<TAB>unit<TAB>confirms X`). -unconf writes primary-only matches
//     (chance-level) as `thin32<TAB>hash<TAB>X<TAB>unit<TAB>?`. Each of these lines is written once per run, even
//     when several part combinations give X.
//   - -single: targets.tsv `kind<TAB>32<TAB>hash` lines or bare 8-hex lines; every matching string is written once
//     per run (even when several part combinations give it) as `kind<TAB>hash<TAB>X`. These include chance hits:
//     expected count = candidates x targets / 2^32 (printed).
//
// A target (or group hash) 00000000 is searched like any other (0 marks an empty slot of the kernel's table, so a
// flag after the table stands for it).
//
// Output is appended. Merge thin32 hits with `python loop/mine_strings.py merge-thin --tried N [--confirmed] <hits>`
// (N = candidates per target), which weighs them by the chance of a random match.
// Kernel: gpuprod's layout (prefix hashed once per last-part length group, last part pre-mixed per alignment), with
// the full finalizer and a thin32 filter (2^18-bit shared-memory bitmap by default, 2^27-bit global bitmap,
// open-addressing table). As in gpuprod the last part is cut into slices of ~6000 entries, one (slice, prefix) per GPU
// thread, slice-major, and blocks are 512 threads (measured on an RTX 4090: 512-thread blocks are 3.5-3.8x faster
// than 64; slicing the last part gives 304 GH/s instead of 36 on a 1M-line last part and +10% on a 26k-line one;
// 2^17 bits and blocks of 768 are no better). The hits of a launch are checked on up to 8 host threads.
//
// Environment (all optional; an integer variable that is set but not an integer is an error):
//
//	GPUTHIN_LOCAL   threads per block, 1..1024 (default: GPUPROD_LOCAL if set, else 512; a value outside 1..1024 in
//	                either is an error)
//	GPUTHIN_LBITS   bits of the shared-memory bitmap, 5..18 (default 18)
//	GPUTHIN_LSPLIT  slices of the last part (default: entries / 6000, at least 2^20 threads, at least 512 entries
//	                per slice)
//	GPUTHIN_STATS   1 = print a STATS line: where the time went
//	CUDA_SCHED      how the host waits for the GPU (tools/cuda); gputhin sets block when it is unset
//
// Build: CGO_ENABLED=0 go build -o gputhin.exe .  (no C compiler; the kernel is kernel.cu, compiled to kernel.ptx by
// tools/cuda/mkptx.py and embedded). Runs on NVIDIA GPUs through the CUDA driver.
package main

import (
	"bufio"
	"bytes"
	_ "embed"
	"fmt"
	"math/bits"
	"os"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"

	"stingray/cuda"
)

const (
	mConst = 0xc6a4a7935bd1e995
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

func thin(s string) uint32 { return uint32(murmur64([]byte(s)) >> 32) }

func le64(b []byte) uint64 {
	var w uint64
	for i := 0; i < 8 && i < len(b); i++ {
		w |= uint64(b[i]) << (8 * i)
	}
	return w
}

func readLines(path string) []string {
	f, err := os.Open(path)
	if err != nil {
		fail(err)
	}
	defer f.Close()
	var out []string
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<24), 1<<24)
	for sc.Scan() {
		out = append(out, strings.TrimRight(sc.Text(), "\r"))
	}
	if err := sc.Err(); err != nil {
		fail(fmt.Errorf("%s: %w", path, err))
	}
	return out
}

func readParts(path string) []string {
	var out []string
	seen := map[string]bool{}
	long := 0
	for _, l := range readLines(path) {
		if l == "" {
			continue
		}
		if l == "<empty>" {
			l = ""
		}
		if len(l) > 255 {
			long++
			continue
		}
		if seen[l] {
			continue
		}
		seen[l] = true
		out = append(out, l)
	}
	if long > 0 {
		fmt.Fprintf(os.Stderr, "gputhin: warning: %s: %d lines over 255 bytes skipped\n", path, long)
	}
	return out
}

func parseHex32(s string) (uint32, bool) {
	s = strings.TrimSpace(s)
	if len(s) != 8 {
		return 0, false
	}
	v, err := strconv.ParseUint(s, 16, 32)
	return uint32(v), err == nil
}

type group struct {
	unit  string
	nodes map[uint32]bool
}

type tmpl struct{ pre, suf string }

var defaultTemplates = []string{"g_{}_shadow", "g_{}_shadow_LOD1", "g_{}_shadow_LOD2", "g_{}_shadow_LOD3", "{}_shadow",
	"grp_{}", "g_{}", "{}_navigation", "g_{}_LOD1", "g_{}_LOD2", "g_{}_lod1", "g_{}_collision", "{}_collision", "c_{}",
	"g_{}_LOD0", "{}_LOD1", "g_{}_shadow_LOD0", "{}_rig", "{}_skeleton", "g_{}_shadow_lod1", "{}_mesh"}

// sortByLen returns a copy of in sorted by length, stable (a counting sort: sort.SliceStable takes most of the
// preparation time on lists of a million strings; this does not).
func sortByLen(in []string) []string {
	maxLen := 0
	for _, s := range in {
		if len(s) > maxLen {
			maxLen = len(s)
		}
	}
	pos := make([]int, maxLen+2)
	for _, s := range in {
		pos[len(s)+1]++
	}
	for i := 1; i < len(pos); i++ {
		pos[i] += pos[i-1]
	}
	out := make([]string, len(in))
	for _, s := range in {
		out[pos[len(s)]] = s
		pos[len(s)]++
	}
	return out
}

// le64s reads up to 8 bytes of s little-endian (zero padded), without allocating.
func le64s(s string) uint64 {
	if len(s) >= 8 {
		return uint64(s[0]) | uint64(s[1])<<8 | uint64(s[2])<<16 | uint64(s[3])<<24 |
			uint64(s[4])<<32 | uint64(s[5])<<40 | uint64(s[6])<<48 | uint64(s[7])<<56
	}
	var w uint64
	for i := 0; i < len(s); i++ {
		w |= uint64(s[i]) << (8 * i)
	}
	return w
}

// envInt: a positive integer from the environment; unset, 0 or negative = def; not an integer = an error.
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

// envOn: an on/off switch from the environment: unset, empty, 0, false, no or off = off; 1, true, yes or on = on (any
// case); anything else is an error.
func envOn(name string) bool {
	switch strings.ToLower(strings.TrimSpace(os.Getenv(name))) {
	case "", "0", "false", "no", "off":
		return false
	case "1", "true", "yes", "on":
		return true
	}
	fail(fmt.Sprintf("%s=%q: want 1 (on) or 0 (off)", name, os.Getenv(name)))
	return false
}

func fail(err any) {
	fmt.Fprintln(os.Stderr, "gputhin:", err)
	os.Exit(1)
}

// cpuSeconds: CPU time (user + kernel) this process has used, for the STATS line.
func cpuSeconds() float64 {
	var c, e, k, u syscall.Filetime
	h, _ := syscall.GetCurrentProcess()
	if syscall.GetProcessTimes(h, &c, &e, &k, &u) != nil {
		return 0
	}
	ft := func(f syscall.Filetime) float64 {
		return float64(uint64(f.HighDateTime)<<32|uint64(f.LowDateTime)) / 1e7 // 100 ns units
	}
	return ft(k) + ft(u)
}

//go:embed kernel.ptx
var kernelPTX []byte

func usage() {
	fmt.Fprintln(os.Stderr, "usage: gputhin [-anynode] [-tmpl templates.txt] [-unconf unconf.tsv] <groups.tsv> <out.tsv> <part1> [part2 ...]\n"+
		"       gputhin -single <targets.tsv> <out.tsv> <part1> [part2 ...]      (longest part last)")
	os.Exit(2)
}

func main() {
	stats := envOn("GPUTHIN_STATS")
	tProg := time.Now()
	args := os.Args[1:]
	single, anynode := false, false
	tmplPath, unconfPath := "", ""
	for len(args) > 0 && strings.HasPrefix(args[0], "-") {
		switch args[0] {
		case "-single":
			single = true
		case "-anynode":
			anynode = true
		case "-tmpl", "-unconf":
			if len(args) < 2 {
				usage()
			}
			if args[0] == "-tmpl" {
				tmplPath = args[1]
			} else {
				unconfPath = args[1]
			}
			args = args[1:]
		default:
			usage()
		}
		args = args[1:]
	}
	if len(args) < 3 {
		usage()
	}

	// targets
	tkind := map[uint32]string{}    // -single: thin -> kind
	byThin := map[uint32][]*group{} // group mode: matching thin -> groups
	var templates []tmpl
	var nGroups int
	var sumNodes float64 // sum over (primary target, group) of node counts, for the chance estimate
	if single {
		for _, l := range readLines(args[0]) {
			p := strings.Split(strings.TrimSpace(l), "\t")
			kind, hx := "thin32", p[len(p)-1]
			if len(p) >= 3 {
				kind = p[0]
				if p[1] != "32" {
					continue
				}
			}
			if v, ok := parseHex32(hx); ok { // 00000000 included: the kernel checks it separately (has0)
				tkind[v] = kind
			}
		}
	} else {
		for _, l := range readLines(args[0]) {
			p := strings.Split(strings.TrimSpace(l), "\t")
			if len(p) < 2 {
				continue
			}
			g := &group{p[0], map[uint32]bool{}}
			prim, okp := parseHex32(p[1])
			if okp {
				g.nodes[prim] = true
			}
			if len(p) > 2 {
				for _, x := range strings.Split(p[2], ",") {
					if v, ok := parseHex32(x); ok {
						g.nodes[v] = true
					}
				}
			}
			if len(g.nodes) < 2 {
				continue
			}
			nGroups++
			if anynode {
				for v := range g.nodes {
					byThin[v] = append(byThin[v], g)
				}
			} else if okp {
				byThin[prim] = append(byThin[prim], g)
			}
		}
		for v, gs := range byThin {
			tkind[v] = "thin32"
			for _, g := range gs {
				sumNodes += float64(len(g.nodes) - 1)
			}
		}
		tl := defaultTemplates
		if tmplPath != "" {
			tl = nil
			for _, l := range readLines(tmplPath) {
				if l = strings.TrimSpace(l); l != "" {
					tl = append(tl, l)
				}
			}
		}
		for _, t := range tl {
			i := strings.Index(t, "{}")
			if i < 0 || strings.Count(t, "{}") != 1 || t == "{}" {
				fail("bad template (need exactly one {} plus text): " + t)
			}
			templates = append(templates, tmpl{t[:i], t[i+2:]})
		}
	}
	if len(tkind) == 0 {
		fail("no thin32 targets")
	}

	var parts [][]string
	for _, p := range args[2:] {
		ps := readParts(p)
		if len(ps) == 0 {
			fail("empty part file " + p)
		}
		parts = append(parts, ps)
	}
	if len(parts) == 1 {
		parts = append([][]string{{""}}, parts...)
	}
	if len(parts)-1 > 12 {
		fail("at most 13 parts")
	}
	prefix, last := parts[:len(parts)-1], parts[len(parts)-1]
	for i, ps := range prefix { // neighbouring threads then share the prefix alignment
		prefix[i] = sortByLen(ps)
	}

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
				words = append(words, le64s(s[j:]))
			}
		}
		hi, lo := bits.Mul64(total, uint64(len(ps)))
		if hi != 0 {
			fail("prefix product too large")
		}
		total = lo
	}
	if len(words) == 0 {
		words = []uint64{0}
	}

	lastSorted := sortByLen(last)
	var gstart, gcount, glen []uint32
	for i, s := range lastSorted {
		if i == 0 || len(s) != len(lastSorted[i-1]) {
			gstart = append(gstart, uint32(i))
			glen = append(glen, uint32(len(s)))
			gcount = append(gcount, 0)
		}
		gcount[len(gcount)-1]++
	}
	// Only the alignments (prefix length mod 8) that some prefix combination has are built and uploaded: with one
	// prefix part of a single length (or none) that is 1 of 8.
	used := [8]bool{true}
	for _, ps := range prefix {
		var res, next [8]bool
		for _, s := range ps {
			res[len(s)&7] = true
		}
		for a := 0; a < 8; a++ {
			for b := 0; b < 8; b++ {
				if used[a] && res[b] {
					next[(a+b)&7] = true
				}
			}
		}
		used = next
	}
	lbase := make([]uint32, len(gstart)*8)
	lmeta := make([]uint32, len(gstart)*8)
	nld := uint64(0)
	for g := range gstart {
		n := int(glen[g])
		for b := 0; b < 8; b++ {
			if !used[b] {
				continue
			}
			first := 8 - b
			stride, meta := uint32(1), uint32(1|1<<17) // the entry ends inside the pending block
			if n >= first && n != 0 {
				rem := n - first
				nfull, tail := uint32(rem/8), uint32(0)
				if rem%8 > 0 {
					tail = 1
				}
				stride = 1 + nfull + tail
				meta = stride | nfull<<8 | tail<<16
			}
			if stride > 255 || nld+uint64(stride)*uint64(gcount[g]) > 1<<32-1 {
				fail("last part too large (entries over ~2000 bytes, or over 4G words in total)")
			}
			lbase[g*8+b], lmeta[g*8+b] = uint32(nld), meta
			nld += uint64(stride) * uint64(gcount[g])
		}
	}
	ldata := make([]uint64, nld, nld+1)
	fill := func(b int) { // every length group at alignment b; the ranges of different alignments are disjoint
		first := 8 - b
		for g := range gstart {
			n := int(glen[g])
			ents := lastSorted[gstart[g] : gstart[g]+gcount[g]]
			o := int(lbase[g*8+b])
			if n < first || n == 0 {
				for i, s := range ents {
					ldata[o+i] = le64s(s)
				}
				continue
			}
			nfull, tail := (n-first)/8, (n-first)%8
			for _, s := range ents {
				ldata[o] = le64s(s[:first])
				o++
				for j := 0; j < nfull; j++ {
					ldata[o] = mixk(le64s(s[first+8*j : first+8*j+8]))
					o++
				}
				if tail > 0 {
					ldata[o] = le64s(s[first+8*nfull:])
					o++
				}
			}
		}
	}
	if nld < 1<<16 {
		for b := 0; b < 8; b++ {
			if used[b] {
				fill(b)
			}
		}
	} else {
		var wg sync.WaitGroup
		for b := 0; b < 8; b++ {
			if used[b] {
				wg.Add(1)
				go func(b int) { defer wg.Done(); fill(b) }(b)
			}
		}
		wg.Wait()
	}
	if len(ldata) == 0 {
		ldata = []uint64{0}
	}

	tsize := uint32(1)
	for tsize < uint32(len(tkind))*4 {
		tsize <<= 1
	}
	table := make([]uint32, tsize+1) // table[tsize]: 1 when 00000000 is a target (0 marks an empty slot)
	lbits := envInt("GPUTHIN_LBITS", 18)
	if lbits < 5 || lbits > 18 {
		fail("GPUTHIN_LBITS must be 5..18 (the local bitmap has to fit in a block's shared memory)")
	}
	lbmask, bmwords := uint32(1)<<lbits-1, uint32(1<<lbits)/32
	bitmap := make([]uint32, bmwords)
	gbitmap := make([]uint32, 1<<22)
	for v := range tkind {
		if v == 0 { // a target 00000000 is the flag after the table, not an entry
			table[tsize] = 1
		} else {
			slot := (v * 0x9E3779B1) & (tsize - 1)
			for table[slot] != 0 {
				slot = (slot + 1) & (tsize - 1)
			}
			table[slot] = v
		}
		b := v & lbmask
		bitmap[b>>5] |= 1 << (b & 31)
		gb := v >> 5
		gbitmap[gb>>5] |= 1 << (gb & 31)
	}
	cands := float64(total) * float64(len(last))
	chance := cands * float64(len(tkind)) / 4294967296.0
	if single {
		fmt.Fprintf(os.Stderr, "gputhin -single: %.3fG candidates, %d thin targets -> expected chance hits %.3g\n",
			cands/1e9, len(tkind), chance)
	} else {
		avg := sumNodes / float64(len(tkind))
		fmt.Fprintf(os.Stderr, "gputhin: %.3fG candidates, %d groups, %d first-check thins%s, %d templates\n",
			cands/1e9, nGroups, len(tkind), map[bool]string{true: " (any node)", false: " (primary)"}[anynode], len(templates))
		fmt.Fprintf(os.Stderr, "gputhin: expected chance first-check hits %.3g, chance confirmed %.3g\n",
			chance, chance*float64(len(templates))*avg/4294967296.0)
	}

	// CUDA setup
	// Wait for the GPU asleep, not spinning: the same rate (launches are ~0.2 s) without a CPU core at 100%.
	// CUDA_SCHED overrides (see tools/cuda).
	if os.Getenv("CUDA_SCHED") == "" {
		os.Setenv("CUDA_SCHED", "block")
	}
	ctx, err := cuda.Open()
	if err != nil {
		fail(err)
	}
	defer ctx.Close()
	mod, err := ctx.Module(kernelPTX)
	if err != nil {
		fail(err)
	}
	kern, err := mod.Kernel("kmain")
	if err != nil {
		fail(err)
	}
	mk := func(err error) {
		if err != nil {
			fail(err)
		}
	}
	if len(pstart) == 0 {
		pstart, pcount = []uint32{0}, []uint32{1}
	}
	bWords, err := cuda.NewBuffer(ctx, words, true)
	mk(err)
	bWoff, err := cuda.NewBuffer(ctx, append(woff, 0), true)
	mk(err)
	bSlen, err := cuda.NewBuffer(ctx, append(slen, 0), true)
	mk(err)
	bPs, err := cuda.NewBuffer(ctx, pstart, true)
	mk(err)
	bPc, err := cuda.NewBuffer(ctx, pcount, true)
	mk(err)
	bGs, err := cuda.NewBuffer(ctx, gstart, true)
	mk(err)
	bGc, err := cuda.NewBuffer(ctx, gcount, true)
	mk(err)
	bGl, err := cuda.NewBuffer(ctx, glen, true)
	mk(err)
	bLd, err := cuda.NewBuffer(ctx, ldata, true)
	mk(err)
	bLb, err := cuda.NewBuffer(ctx, lbase, true)
	mk(err)
	bLm, err := cuda.NewBuffer(ctx, lmeta, true)
	mk(err)
	bTab, err := cuda.NewBuffer(ctx, table, true)
	mk(err)
	bBm, err := cuda.NewBuffer(ctx, bitmap, true)
	mk(err)
	bGbm, err := cuda.NewBuffer(ctx, gbitmap, true)
	mk(err)
	const maxHits = 1 << 20
	bN, err := cuda.NewBuffer(ctx, make([]uint32, 1), true)
	mk(err)
	bHp, err := cuda.NewBuffer(ctx, make([]uint64, maxHits), false)
	mk(err)
	bHl, err := cuda.NewBuffer(ctx, make([]uint32, maxHits), false)
	mk(err)
	local := uint64(512)
	for _, name := range []string{"GPUPROD_LOCAL", "GPUTHIN_LOCAL"} { // GPUTHIN_LOCAL wins when both are set
		if s := os.Getenv(name); s != "" {
			v, err := strconv.Atoi(s)
			if err != nil || v < 1 || v > 1024 {
				fail(fmt.Sprintf("%s=%q: threads per block must be 1..1024", name, s))
			}
			local = uint64(v)
		}
	}
	// Split every last-part length group into lsplit slices across threads, as gpuprod does: about 6000 last-part
	// entries per thread (the slice the running threads read stays in the GPU's cache), at least ~1M threads when the
	// prefix side is tiny, never under 512 entries per thread. Measured on an RTX 4090: see gpuprod/run.go.
	lsplit := (uint64(len(last)) + 3000) / 6000
	if want := uint64(1 << 20); total < want {
		if need := (want + total - 1) / total; need > lsplit {
			lsplit = need
		}
	}
	if m := uint64(len(last)) / 512; lsplit > m {
		lsplit = m
	}
	if lsplit < 1 {
		lsplit = 1
	}
	if v := envInt("GPUTHIN_LSPLIT", 0); v > 0 {
		lsplit = uint64(v)
	}
	hi, threads := bits.Mul64(total, lsplit)
	if hi != 0 {
		fail("thread count overflow")
	}

	outf, err := os.OpenFile(args[1], os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	if err != nil {
		fail(err)
	}
	defer outf.Close()
	out := bufio.NewWriter(outf)
	defer out.Flush()
	var unconf *bufio.Writer
	if unconfPath != "" {
		uf, err := os.OpenFile(unconfPath, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
		if err != nil {
			fail(err)
		}
		defer uf.Close()
		unconf = bufio.NewWriter(uf)
		defer unconf.Flush()
	}

	seen := map[string]bool{}
	firstHits, confirmed := 0, 0
	// A big run sends hundreds of thousands of chance first-check hits back per second, and group mode hashes every
	// template for each: the hits of a launch are checked on several host threads (check), each filling its own
	// hitWork; the results are then written in order by one thread (merge). No strings are built and fmt is not
	// called for a hit that leads nowhere.
	const hexd = "0123456789abcdef"
	type confRes struct {
		g  *group
		d  string // the derived string that hit another node of g
		dt uint32
	}
	type hitRes struct {
		th    uint32
		name  string
		confs []confRes
		unc   []*group // groups this hit did not confirm in (only kept with -unconf)
	}
	type hitWork struct {
		first int      // hits whose thin32 really is a target
		lines []byte   // -single: finished output lines
		res   []hitRes // group mode
	}
	check := func(lo, hi int, w *hitWork) {
		idx := make([]int, len(prefix))
		var nb, tb []byte
		for i := lo; i < hi; i++ {
			q := bHp.Items[i]
			for p := len(prefix) - 1; p >= 0; p-- {
				c := uint64(len(prefix[p]))
				idx[p] = int(q % c)
				q /= c
			}
			nb = nb[:0]
			for p := range prefix {
				nb = append(nb, prefix[p][idx[p]]...)
			}
			nb = append(nb, lastSorted[bHl.Items[i]]...)
			th := uint32(murmur64(nb) >> 32)
			kind, ok := tkind[th]
			if !ok {
				continue
			}
			w.first++
			if single { // kind<TAB>thin32<TAB>name
				w.lines = append(append(w.lines, kind...), '\t')
				for sh := 28; sh >= 0; sh -= 4 {
					w.lines = append(w.lines, hexd[th>>uint(sh)&15])
				}
				w.lines = append(append(append(w.lines, '\t'), nb...), '\n')
				continue
			}
			var r hitRes
			for _, g := range byThin[th] {
				conf := false
				for _, t := range templates {
					tb = append(append(append(tb[:0], t.pre...), nb...), t.suf...)
					dt := uint32(murmur64(tb) >> 32)
					if dt == th || !g.nodes[dt] {
						continue
					}
					conf = true
					r.confs = append(r.confs, confRes{g, string(tb), dt})
				}
				if !conf && unconf != nil {
					r.unc = append(r.unc, g)
				}
			}
			if len(r.confs)+len(r.unc) > 0 {
				r.th, r.name = th, string(nb)
				w.res = append(w.res, r)
			}
		}
	}
	seenUnc := map[string]bool{} // -unconf lines written (unit, X)
	written := 0                 // -single: lines written (each string once per run, though several part combinations can give it)
	merge := func(w *hitWork) {
		firstHits += w.first
		for b := w.lines; len(b) > 0; {
			n := bytes.IndexByte(b, '\n') + 1
			if l := string(b[:n]); !seen[l] { // kind and hash follow from the string, so the line stands for it
				seen[l] = true
				written++
				out.WriteString(l)
			}
			b = b[n:]
		}
		for _, r := range w.res {
			for _, c := range r.confs {
				if key := c.g.unit + "\x00" + r.name + "\x00" + c.d; !seen[key] {
					seen[key] = true
					confirmed++
					fmt.Fprintf(out, "thin32\t%08x\t%s\t%s\t%s\n", r.th, r.name, c.g.unit, c.d)
					fmt.Fprintf(out, "thin32\t%08x\t%s\t%s\tconfirms %s\n", c.dt, c.d, c.g.unit, r.name)
					fmt.Printf("%s\t%08x\t%s\t(+ %s)\n", c.g.unit, r.th, r.name, c.d)
				}
			}
			for _, g := range r.unc { // each line once per run (two part combinations can give the same X)
				if key := g.unit + "\x00" + r.name; !seenUnc[key] {
					seenUnc[key] = true
					fmt.Fprintf(unconf, "thin32\t%08x\t%s\t%s\t?\n", r.th, r.name, g.unit)
				}
			}
		}
	}
	hitThreads := runtime.NumCPU()
	if hitThreads > 8 {
		hitThreads = 8
	}

	nprefix := uint32(len(prefix))
	var stLaunches int // GPUTHIN_STATS=1: where the time went
	var stGPU, stHits time.Duration
	chunk := uint64(1 << 14)
	start := time.Now()
	lastReport := start
	for base := uint64(0); base < threads; {
		n := chunk
		if base+n > threads {
			n = threads - base
		}
		stLaunches++
		bN.Items[0] = 0
		mk(bN.Write())
		t0 := time.Now()
		// argument sizes must match kmain's parameters: base, total ulong; the rest uint
		mk(kern.Launch(n, local, int(bmwords)*4, bWords, bWoff, bSlen, bPs, bPc, bGs, bGc, bGl,
			bLd, bLb, bLm, bTab, bBm, bGbm, bN, bHp, bHl,
			base, threads, nprefix, uint32(len(gstart)), tsize-1, uint32(maxHits), uint32(lsplit), lbmask, bmwords, total))
		mk(ctx.Sync())
		dt := time.Since(t0)
		stGPU += dt
		tHits := time.Now()
		mk(bN.Read())
		nh := int(bN.Items[0])
		if nh > maxHits {
			if n > 1 { // too many (chance) hits in one launch: redo this range in smaller launches
				chunk = n / 4
				if chunk == 0 {
					chunk = 1
				}
				continue
			}
			fmt.Fprintf(os.Stderr, "gputhin: warning: %d hits for one prefix, only %d kept\n", nh, maxHits)
			nh = maxHits
		}
		if nh > 0 {
			mk(bHp.ReadN(0, nh))
			mk(bHl.ReadN(0, nh))
			nw := 1
			if nh >= 4096 {
				nw = hitThreads
			}
			works := make([]hitWork, nw)
			var wg sync.WaitGroup
			for k := 0; k < nw; k++ {
				wg.Add(1)
				go func(k int) {
					defer wg.Done()
					check(nh*k/nw, nh*(k+1)/nw, &works[k])
				}(k)
			}
			wg.Wait()
			for k := range works {
				merge(&works[k])
			}
		}
		stHits += time.Since(tHits)
		base += n
		if dt < 150*time.Millisecond && chunk < 1<<30 && nh < maxHits/8 {
			chunk *= 2
		} else if dt > 600*time.Millisecond && chunk > 64 {
			chunk /= 2
		}
		if time.Since(lastReport) > 10*time.Second {
			done := float64(base) / float64(lsplit) * float64(len(last))
			el := time.Since(start).Seconds()
			fmt.Fprintf(os.Stderr, "gputhin: %.1f%%  %.2f GH/s  %d first-check hits, %d confirmed\n",
				100*float64(base)/float64(threads), done/el/1e9, firstHits, confirmed)
			lastReport = time.Now()
		}
	}
	el := time.Since(start)
	if stats {
		fmt.Fprintf(os.Stderr, "gputhin: STATS rate=%.3f launches=%d gpu=%.3fs loop=%.3fs hits=%.3fs firsthits=%d setup=%.3fs cpu=%.3fs\n",
			cands/el.Seconds()/1e9, stLaunches, stGPU.Seconds(), el.Seconds(), stHits.Seconds(), firstHits, start.Sub(tProg).Seconds(), cpuSeconds())
	}
	if single {
		fmt.Fprintf(os.Stderr, "gputhin: done %s, %.2f GH/s, %d hits (expected chance %.3g)\n",
			el.Round(time.Second), cands/el.Seconds()/1e9, written, chance)
	} else {
		fmt.Fprintf(os.Stderr, "gputhin: done %s, %.2f GH/s, %d first-check hits (expected chance %.3g), %d confirmed\n",
			el.Round(time.Second), cands/el.Seconds()/1e9, firstHits, chance, confirmed)
	}
}
