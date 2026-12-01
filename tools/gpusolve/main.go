// gpusolve: GPU (CUDA) MurmurHash64A cracker that SOLVES one unknown block of a name instead of guessing it.
//
//	gpusolve [-ends FILE] [-charset S] [-min N] [-max N] [-vocab FILE] [-group FILE] <targets.tsv> <out.tsv> <part1> [part2 ...]
//	gpusolve [-charset S] [-vocab FILE] [-group FILE] -batch JOBS
//
// A name is   <beginning> <U> <ending>
//   - beginning: every concatenation of one line from each part file, as in gpuprod (`<empty>` = empty string);
//   - U: 1-8 unknown bytes, all inside one 8-byte block of the name, COMPUTED, not tried;
//   - ending: one line of the -ends file (known text after U; default: nothing, so U ends the name).
//
// How (MurmurHash64A is invertible block by block): each block does state = (state ^ mixk(block)) * m, then the
// tail is XORed in, multiplied, and finalized, all invertible. For each ending, alignment and target the host runs
// the target BACKWARD through the finalizer, the tail and every block of the ending after U's block, which gives
// W = (state after U's block) * m^-1. The GPU hashes the beginning FORWARD (with the name's total length, which
// MurmurHash64A mixes in first) to the state S before U's block, and then
//
//	U's block = unmixk(W ^ S)      (a full block)       or     W ^ S      (when U's block is the name's last, partial one)
//
// One XOR per (beginning, ending, length, target) instead of 37^u guesses. The block is a hit when its bytes that
// belong to the beginning and to the ending match exactly (a strong check: rarely is U alone in its block), bytes
// past the end are zero, and the unknown bytes are all in -charset.
//
// Limits: U must sit inside one block: u <= 8 - (len(beginning) % 8). For longer unknowns, put brute-force parts
// (a part with every character, or a word list) at the end of the beginning: the GPU guesses those bytes and solves
// the rest. Cost: beginnings x endings x lengths x targets, so it suits few targets (<= ~100) and short ending lists.
// Every solve is an exact preimage, so chance "names" whose unknown bytes happen to be readable are expected, at
// (charset/256)^u x 256^-(known bytes in U's block) per try; -vocab sends the implausible ones to a review file.
//
// -group FILE (hash<TAB>group per line): when at least two targets of one group solve from the same beginning with at
// least 3 solved bytes each (in -charset; no vocabulary check), their names are written to <out.tsv>.group.tsv as
// `group:<g><TAB>hash<TAB>name` (and printed). A second hash instead of a vocabulary, but not proof: at about 1e9
// beginnings chance pairs confirm too (each member needs only 3 bytes in -charset). Every hit is still sorted by
// -vocab into out.tsv or the review file as usual. Names are deduplicated before the 3-byte check, so use -min 3.
//
// -batch JOBS runs many jobs on one GPU setup: one job per line, tab separated: targets, out.tsv, ends file or -,
// min, max, part1 [, part2 ...]. -charset, -vocab and -group apply to every job; -ends, -min, -max or positional
// arguments next to -batch are an error (each job line has its own).
//
// Input lines (parts, -ends, -vocab, -group) over 255 bytes are skipped with a warning that counts them (the kernel
// keeps string lengths in a byte). The backward table W (endings x 9 x targets x 8 bytes) must fit in 3/4 of the
// GPU's memory, else the job stops with an error before allocating it: run fewer endings or targets per run.
//
// Environment (all optional; an integer variable that is set but not an integer is an error):
//
//	GPUSOLVE_WORK=N    most solves per GPU thread (default 4096; small jobs get lighter threads, down to 256)
//	GPUSOLVE_CHUNK=N   GPU threads in a job's first launch (default 1048576); launches then grow or shrink to ~0.15-0.6 s
//	GPUSOLVE_BLOCK=N   threads per block, 1..1024 (default 128; anything else is an error)
//	GPUSOLVE_STATS=1   print per-job thread, slice and launch counts and per-phase times (default off)
//	GPUSOLVE_NOWARM=1  in -batch mode, do not pre-open the batch's input files on background goroutines (default: pre-open)
//	CUDA_SCHED         how the host waits for the GPU (see tools/cuda/cuda.go)
//
// Build: go build -o gpusolve.exe .   (pure Go; the kernel is kernel.cu, compiled to kernel.ptx by
// tools/cuda/mkptx.py and embedded). Runs on NVIDIA GPUs through the CUDA driver.
package main

import (
	"bufio"
	_ "embed"
	"flag"
	"fmt"
	"math/bits"
	"os"
	"sort"
	"strconv"
	"strings"
	"time"

	"stingray/cuda"
)

const (
	mConst = 0xc6a4a7935bd1e995
	mInv   = 0x5f7a0ea7e59b19bd
	rConst = 47
)

func mixk(k uint64) uint64 { k *= mConst; k ^= k >> rConst; k *= mConst; return k }
func unxs(x uint64) uint64 { return x ^ (x >> rConst) }
func le64(b []byte) uint64 {
	var w uint64
	for i := 0; i < 8 && i < len(b); i++ {
		w |= uint64(b[i]) << (8 * i)
	}
	return w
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

// backW: for target t, an ending e that starts q bytes into U's block (1 <= q <= 8), returns W, whether U's block is
// a full block, how many name bytes it holds (nb), and the mask/value of the ending's bytes inside it.
func backW(t uint64, e string, q int) (w uint64, full bool, nb int, emask, evalue uint64) {
	hEnd := unxs(unxs(t) * mInv) // state after the last multiply (before the finalizer)
	head := 8 - q                // ending bytes inside U's block if it is a full block
	if len(e) < head {           // U's block is the name's last, partial block: tail = W ^ S
		nb = q + len(e)
		for i := 0; i < len(e); i++ {
			emask |= 0xff << (8 * (q + i))
			evalue |= uint64(e[i]) << (8 * (q + i))
		}
		return hEnd * mInv, false, nb, emask, evalue
	}
	for i := 0; i < head; i++ {
		emask |= 0xff << (8 * (q + i))
		evalue |= uint64(e[i]) << (8 * (q + i))
	}
	rest := []byte(e[head:])
	a := hEnd // state after the last processed piece; walk back through the rest of the ending
	nfull, tail := len(rest)/8, len(rest)%8
	if tail > 0 {
		a = a*mInv ^ le64(rest[nfull*8:]) // undo the tail: state after the last full block
	}
	for i := nfull - 1; i >= 0; i-- {
		a = a*mInv ^ mixk(le64(rest[i*8:])) // undo block i: state after the previous block
	}
	return a * mInv, true, 8, emask, evalue // a = state after U's block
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

func fail(err any) { fmt.Fprintln(os.Stderr, "gpusolve:", err); os.Exit(1) }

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
		if len(l) > 255 { // the kernel keeps string lengths in a byte
			long++
			continue
		}
		out = append(out, l)
	}
	if err := sc.Err(); err != nil {
		fail(fmt.Errorf("%s: %w", path, err))
	}
	if long > 0 {
		fmt.Fprintf(os.Stderr, "gpusolve: warning: %s: %d lines over 255 bytes skipped\n", path, long)
	}
	return out
}

func readTargets(path string) ([]uint64, map[uint64]string) {
	f, err := os.Open(path)
	if err != nil {
		fail(err)
	}
	defer f.Close()
	kinds := map[uint64]string{}
	var list []uint64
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
			if _, dup := kinds[v]; !dup {
				list = append(list, v)
			}
			kinds[v] = kind
		}
	}
	if err := sc.Err(); err != nil {
		fail(fmt.Errorf("%s: %w", path, err))
	}
	return list, kinds
}

// plausible: the last path part of name splits on "_" into vocab words (2+ characters, optionally with up to 3 digits
// stuck on, like beige1) or numbers of up to 3 digits
// ("__" only before "array"). With no vocab, nothing is plausible: every hit goes to the review file.
func plausible(name string, vocab map[string]bool) bool {
	if len(vocab) == 0 {
		return false
	}
	leaf := strings.ToLower(name[strings.LastIndex(name, "/")+1:])
	if strings.Contains(strings.ReplaceAll(leaf, "__array", ""), "__") {
		return false
	}
	for _, w := range strings.Split(leaf, "_") {
		if w == "" {
			continue
		}
		if len(w) <= 3 && strings.Trim(w, "0123456789") == "" {
			continue
		}
		if len(w) >= 2 && vocab[w] {
			continue
		}
		// a vocab word with up to 3 digits stuck to it (real names do this: beige1, yellow_011, helmet1)
		if base := strings.TrimRight(w, "0123456789"); len(base) >= 3 && len(w)-len(base) <= 3 && vocab[base] {
			continue
		}
		return false
	}
	return true
}

//go:embed kernel.ptx
var kernelPTX []byte

func main() {
	noWarm := envOn("GPUSOLVE_NOWARM")
	charset := flag.String("charset", "abcdefghijklmnopqrstuvwxyz0123456789_", "allowed bytes for the solved bytes")
	umin := flag.Int("min", 1, "fewest unknown bytes")
	umax := flag.Int("max", 8, "most unknown bytes (<= 8)")
	vocabPath := flag.String("vocab", "", "word list: hits whose last path part splits into these words (2+ characters) or numbers of up to 3 digits go to out.tsv; the rest to <out>.solve.tsv")
	endsPath := flag.String("ends", "", "known endings after the unknown bytes, one per line (default: none, the unknown bytes end the name)")
	groupPath := flag.String("group", "", "group file (hash<TAB>group per line): when >= 2 targets of the same group solve from the same beginning with >= 3 solved bytes each (in -charset; no vocabulary check), their names are written to <out>.group.tsv as group:<g> lines; the -vocab sorting of every hit still applies")
	batch := flag.String("batch", "", "job file: one job per line, tab separated: targets, out.tsv, ends file or -, min, max, part1 [, part2 ...]; one GPU setup for all jobs")
	flag.Parse()
	args := flag.Args()
	tMain := time.Now()
	stats := envOn("GPUSOLVE_STATS")
	var ph [6]time.Duration
	defer func() {
		if stats {
			fmt.Fprintln(os.Stderr, "gpusolve: phases read", ph[0], "tables", ph[1], "buffers", ph[2], "files", ph[3], "loop", ph[4], "release", ph[5])
		}
	}()
	defer func() { fmt.Fprintf(os.Stderr, "gpusolve: total %s\n", time.Since(tMain).Round(time.Millisecond)) }()
	if *batch == "" && (len(args) < 3 || *umin < 1 || *umax > 8 || *umin > *umax) {
		fmt.Fprintln(os.Stderr, "usage: gpusolve [-ends FILE] [-charset S] [-min N] [-max N] [-vocab FILE] [-group FILE] <targets.tsv> <out.tsv> <part1> [part2 ...]")
		fmt.Fprintln(os.Stderr, "       gpusolve [-charset S] [-vocab FILE] [-group FILE] -batch JOBS")
		os.Exit(2)
	}
	if *batch != "" { // every job line has its own ends file, min, max, targets and parts
		var set []string
		flag.Visit(func(f *flag.Flag) {
			if f.Name == "ends" || f.Name == "min" || f.Name == "max" {
				set = append(set, "-"+f.Name)
			}
		})
		if len(args) > 0 {
			set = append(set, "positional arguments")
		}
		if len(set) > 0 {
			fmt.Fprintf(os.Stderr, "gpusolve: -batch takes the ends file, min, max, targets and parts from each job line: "+
				"remove %s\n", strings.Join(set, ", "))
			os.Exit(2)
		}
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
	kern, err := mod.Kernel("ksolve")
	if err != nil {
		fail(err)
	}
	mk := func(err error) {
		if err != nil {
			fail(err)
		}
	}
	// GPU objects shared by every job
	cs := make([]uint32, 8)
	for i := 0; i < len(*charset); i++ {
		c := (*charset)[i]
		cs[c>>5] |= 1 << (c & 31)
	}
	bCs, err := cuda.NewBuffer(ctx, cs, true)
	mk(err)
	const maxHits = 1 << 20
	bN, err := cuda.NewBuffer(ctx, make([]uint32, 1), true)
	mk(err)
	bHp, err := cuda.NewBuffer(ctx, make([]uint64, maxHits), false)
	mk(err)
	bHpair, err := cuda.NewBuffer(ctx, make([]uint32, maxHits), false)
	mk(err)
	bHt, err := cuda.NewBuffer(ctx, make([]uint32, maxHits), false)
	mk(err)
	bHv, err := cuda.NewBuffer(ctx, make([]uint64, maxHits), false)
	mk(err)
	envInt := func(name string, def int) int { // unset, 0 or negative = def; not an integer = an error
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
	threadWork := envInt("GPUSOLVE_WORK", 4096)   // most solves per GPU thread
	startChunk := envInt("GPUSOLVE_CHUNK", 1<<20) // threads in a job's first launch
	local := 128
	if s := os.Getenv("GPUSOLVE_BLOCK"); s != "" {
		v, err := strconv.Atoi(s)
		if err != nil || v < 1 || v > 1024 {
			fail(fmt.Sprintf("GPUSOLVE_BLOCK=%q: threads per block must be 1..1024", s))
		}
		local = v
	}
	// one job: everything below runs per job on the GPU objects made above
	solve := func(args []string, umin, umax *int, endsPath *string) {
		tJob := time.Now()
		var nLaunch int
		var gpuT time.Duration
		tlist, kinds := readTargets(args[0])
		if len(tlist) == 0 {
			fail("no 64-bit targets")
		}
		var parts [][]string
		for _, p := range args[2:] {
			ps := readParts(p)
			if len(ps) == 0 {
				fail("empty part file " + p)
			}
			parts = append(parts, ps)
		}
		for _, ps := range parts { // equal lengths together: the kernel rehashes the beginning only when the length changes
			sort.SliceStable(ps, func(i, j int) bool { return len(ps[i]) < len(ps[j]) })
		}
		// The kernel loops the LAST part inside each GPU thread. A long last part (or a lone part) would make threads
		// too heavy or too few, so it gets an empty part behind it and is spread over threads like the other parts.
		if n := len(parts[len(parts)-1]); len(parts) == 1 || n > 1<<16 {
			parts = append(parts, []string{""})
		}
		if len(parts) > 13 {
			fail("at most 12 parts")
		}
		cLast := uint64(len(parts[len(parts)-1]))
		tP1 := time.Now()
		ends := []string{""}
		if *endsPath != "" {
			ends = readParts(*endsPath)
			if len(ends) == 0 {
				fail("empty -ends file")
			}
		}
		var words []uint64
		var woff, pstart, pcount []uint32
		var slen []uint8
		total := uint64(1)
		for _, ps := range parts {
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
				fail("product too large")
			}
			total = lo
		}
		if len(words) == 0 {
			words = []uint64{0}
		}
		// (ending, u) pairs grouped by extra length d = u + len(ending): the GPU hashes the beginning once per d
		byD := map[uint32][][2]uint32{}
		for e, s := range ends {
			for u := *umin; u <= *umax; u++ {
				d := uint32(u + len(s))
				byD[d] = append(byD[d], [2]uint32{uint32(e), uint32(u)})
			}
		}
		var dext, dstart, dcount, pe []uint32
		var pu []uint8
		var ds []uint32
		for d := range byD {
			ds = append(ds, d)
		}
		sort.Slice(ds, func(i, j int) bool { return ds[i] < ds[j] })
		for _, d := range ds {
			dext = append(dext, d)
			dstart = append(dstart, uint32(len(pe)))
			dcount = append(dcount, uint32(len(byD[d])))
			prs := byD[d]
			sort.SliceStable(prs, func(i, j int) bool { return prs[i][1] < prs[j][1] }) // by u: the kernel stops at the first u that does not fit
			for _, pr := range prs {
				pe = append(pe, pr[0])
				pu = append(pu, uint8(pr[1]))
			}
		}
		// backward tables per (ending, q, target)
		nt := len(tlist)
		// W is endings x 9 x targets x 8 bytes, on the host and on the GPU: check it fits before allocating it
		if wb := float64(len(ends)) * 9 * float64(nt) * 8; ctx.Mem > 0 && wb > float64(ctx.Mem)*3/4 {
			fail(fmt.Sprintf("the backward table needs %.1f GB (%d endings x 9 x %d targets x 8 bytes), more than 3/4 of "+
				"the GPU's %.1f GB: run fewer endings or fewer targets per run (split the -ends file or the targets)",
				wb/1e9, len(ends), nt, float64(ctx.Mem)/1e9))
		}
		W := make([]uint64, len(ends)*9*nt)
		fullf := make([]uint8, len(ends)*9)
		emask := make([]uint64, len(ends)*9)
		evalue := make([]uint64, len(ends)*9)
		for e, s := range ends {
			for q := 1; q <= 8; q++ {
				ei := e*9 + q
				for t, tv := range tlist {
					w, full, nb, em, ev := backW(tv, s, q)
					W[ei*nt+t] = w
					if t == 0 {
						if full {
							fullf[ei] = 1
						}
						if !full { // a partial last block: the bytes past the name's end must be zero
							em |= ^uint64(0) << (8 * uint(nb))
						}
						emask[ei], evalue[ei] = em, ev
					}
				}
			}
		}
		fmt.Fprintf(os.Stderr, "gpusolve: %d beginnings x %d endings x %d-%d unknown bytes x %d targets; charset %d bytes\n",
			total, len(ends), *umin, *umax, nt, len(*charset))

		tP2 := time.Now()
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
		bDext, err := cuda.NewBuffer(ctx, dext, true)
		mk(err)
		bDst, err := cuda.NewBuffer(ctx, dstart, true)
		mk(err)
		bDcn, err := cuda.NewBuffer(ctx, dcount, true)
		mk(err)
		bPe, err := cuda.NewBuffer(ctx, pe, true)
		mk(err)
		bPu, err := cuda.NewBuffer(ctx, pu, true)
		mk(err)
		bW, err := cuda.NewBuffer(ctx, W, true)
		mk(err)
		bFull, err := cuda.NewBuffer(ctx, fullf, true)
		mk(err)
		bEm, err := cuda.NewBuffer(ctx, emask, true)
		mk(err)
		bEv, err := cuda.NewBuffer(ctx, evalue, true)
		mk(err)
		// Slices: see kernel.cu. Work of one d for one beginning-without-last-part: every last-part entry is appended
		// to the hash (counted as hashW solves) and solved for every pair of the d and every target.
		const hashW = 4
		// Work per GPU thread: up to threadWork solves. A small job gets lighter threads (down to 256 solves), because a
		// launch is not over before its slowest thread, and a single GPU thread is slow: a tiny job with heavy
		// threads takes milliseconds where light ones take a fraction of one.
		jobWork := float64(total/cLast) * float64(cLast) * (hashW*float64(len(dext)) + float64(len(pe))*float64(nt))
		budget := uint64(threadWork)
		if small := uint64(jobWork / (1 << 18)); small < budget {
			budget = max(small, 256)
		}
		var slices []uint32
		for {
			slices = slices[:0]
			acc, open := uint64(0), false
			var cur [8]uint32
			flush := func() {
				if open {
					slices = append(slices, cur[:]...)
					open, acc = false, 0
				}
			}
			split := func(n, per uint64) (uint64, uint64) { // n items in pieces of at most per: piece count, piece size
				if per < 1 {
					per = 1
				}
				k := (n + per - 1) / per
				return k, (n + k - 1) / k
			}
			for di := range dext {
				np := uint64(dcount[di])
				p0, p1 := dstart[di], dstart[di]+dcount[di]
				perJ := hashW + np*uint64(nt)
				w := cLast * perJ
				if w <= 2*budget {
					if open && acc+w > budget {
						flush()
					}
					if !open {
						cur = [8]uint32{uint32(di), 0, p0, 0, 0, uint32(nt), 0, uint32(cLast)}
						open = true
					}
					cur[1], cur[3] = uint32(di+1), p1
					acc += w
					continue
				}
				flush()
				// too much for one thread: split the last part, then the pairs, then the targets
				_, js := split(cLast, budget/perJ)
				ps, ts := np, uint64(nt)
				if perJ > 2*budget {
					_, ps = split(np, budget/uint64(nt))
					if uint64(nt) > 2*budget {
						_, ts = split(uint64(nt), budget)
					}
				}
				for j := uint64(0); j < cLast; j += js {
					for p := uint64(0); p < np; p += ps {
						for t := uint64(0); t < uint64(nt); t += ts {
							slices = append(slices, uint32(di), uint32(di+1), p0+uint32(p), p0+uint32(min(p+ps, np)),
								uint32(t), uint32(min(t+ts, uint64(nt))), uint32(j), uint32(min(j+js, cLast)))
						}
					}
					if len(slices) > 8<<22 {
						break
					}
				}
				if len(slices) > 8<<22 {
					break
				}
			}
			flush()
			if len(slices) <= 8<<22 {
				break
			}
			budget *= 4 // too many slices: heavier threads
		}
		nslice := uint64(len(slices) / 8)
		totalPP := total / cLast // beginnings without the last part
		if hi, _ := bits.Mul64(totalPP, nslice); hi != 0 {
			fail("product too large")
		}
		total2 := totalPP * nslice // GPU threads
		bSl, err := cuda.NewBuffer(ctx, slices, true)
		mk(err)

		tP3 := time.Now()
		out, err := os.OpenFile(args[1], os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
		if err != nil {
			fail(err)
		}
		defer out.Close()
		// Every solve is an exact preimage, so chance "names" whose solved bytes happen to be readable are expected.
		// Only names whose last path part passes plausible() go to out.tsv; the rest go to <out>.solve.tsv for review.
		side, err := os.OpenFile(args[1]+".solve.tsv", os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
		if err != nil {
			fail(err)
		}
		defer side.Close()
		vocab := map[string]bool{}
		if *vocabPath != "" {
			for _, w := range readParts(*vocabPath) {
				vocab[strings.ToLower(w)] = true
			}
		}
		review := 0
		// -group: two targets of one group solving from the SAME beginning confirm each other (group.go)
		var gc *groupConfirm
		var gout *os.File
		gFound := 0
		if *groupPath != "" {
			grp, bad := parseGroups(readParts(*groupPath))
			if bad > 0 {
				fmt.Fprintf(os.Stderr, "gpusolve: warning: -group: %d lines without a hash and a group skipped\n", bad)
			}
			fmt.Fprintf(os.Stderr, "gpusolve: -group: %d targets in groups\n", len(grp))
			gc = newGroupConfirm(grp)
			gout, err = os.OpenFile(args[1]+".group.tsv", os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
			if err != nil {
				fail(err)
			}
			defer gout.Close()
		}

		idx := make([]int, len(parts))
		seen := map[string]bool{}
		found := 0
		chunk := uint64(startChunk)
		start := time.Now()
		lastRep := start
		for base := uint64(0); base < total2; {
			n := chunk
			if base+n > total2 {
				n = total2 - base
			}
			bN.Items[0] = 0
			mk(bN.Write())
			t0 := time.Now()
			// argument sizes follow ksolve's parameters in kernel.cu: uint32 for uint, uint64 for ulong
			mk(kern.Launch(n, uint64(local), 0, bWords, bWoff, bSlen, bPs, bPc, uint32(len(parts)),
				bDext, bDst, bDcn, bPe, bPu, bW, uint32(nt),
				bFull, bEm, bEv, bCs, bSl, uint32(nslice),
				bN, bHp, bHpair, bHt, bHv, uint32(maxHits), uint32(base/totalPP), uint64(base%totalPP), uint64(totalPP)))
			mk(ctx.Sync())
			dt := time.Since(t0)
			nLaunch++
			gpuT += dt
			mk(bN.Read())
			nh := int(bN.Items[0])
			if nh > 0 {
				if nh > maxHits && chunk > 256 { // the hit buffer overflowed: the same range again in smaller launches
					chunk = max(chunk/4, 256)
					continue
				}
				if nh > maxHits {
					fmt.Fprintf(os.Stderr, "gpusolve: warning: %d candidates in one launch, %d kept (use a longer -min or a narrower charset)\n", nh, maxHits)
					nh = maxHits
				}
				mk(bHp.ReadN(0, nh))
				mk(bHpair.ReadN(0, nh))
				mk(bHt.ReadN(0, nh))
				mk(bHv.ReadN(0, nh))
				for i := 0; i < nh; i++ {
					q := bHp.Items[i]
					for p := len(parts) - 1; p >= 0; p-- {
						c := uint64(len(parts[p]))
						idx[p] = int(q % c)
						q /= c
					}
					var sb strings.Builder
					for p := range parts {
						sb.WriteString(parts[p][idx[p]])
					}
					pre := sb.String()
					r := len(pre) % 8
					pi := bHpair.Items[i]
					u, e := int(pu[pi]), ends[pe[pi]]
					v := bHv.Items[i]
					mid := make([]byte, u)
					for j := 0; j < u; j++ {
						mid[j] = byte(v >> (8 * (r + j)))
					}
					name := pre + string(mid) + e
					h := murmur64([]byte(name))
					if h != tlist[bHt.Items[i]] || seen[name] {
						continue
					}
					seen[name] = true
					if gc != nil {
						for _, gl := range gc.add(h, name, pre, u) {
							fmt.Fprintln(gout, gl)
							fmt.Println(gl)
							gFound++
						}
					}
					if plausible(name, vocab) {
						fmt.Fprintf(out, "%s\t%016x\t%s\n", kinds[h], h, name)
						fmt.Printf("%s\t%016x\t%s\n", kinds[h], h, name)
						found++
					} else {
						fmt.Fprintf(side, "%s\t%016x\t%s\n", kinds[h], h, name)
						review++
					}
				}
			}
			base += n
			if dt < 150*time.Millisecond && chunk < 1<<30 {
				chunk *= 2
			} else if dt > 600*time.Millisecond && chunk > 16 {
				chunk /= 2
			}
			if time.Since(lastRep) > 10*time.Second {
				el := time.Since(start).Seconds()
				fmt.Fprintf(os.Stderr, "gpusolve: %.1f%%  %.3g beginnings/s  %d hits\n", 100*float64(base)/float64(total2),
					float64(base)/float64(nslice)*float64(cLast)/el, found)
				lastRep = time.Now()
			}
		}
		el := time.Since(start)
		if gc != nil {
			fmt.Fprintf(os.Stderr, "gpusolve: -group: %d group-confirmed names in %s.group.tsv\n", gFound, args[1])
		}
		fmt.Fprintf(os.Stderr, "gpusolve: done %s, %.3g beginnings/s, %d hits, %d for review in %s.solve.tsv\n",
			el.Round(time.Millisecond), float64(total)/el.Seconds(), found, review, args[1])
		if stats {
			fmt.Fprintf(os.Stderr, "gpusolve: stats threads %d (nslice %d, budget %d, pairs %d, nd %d, cLast %d) launches %d, in launches %s, loop %s, setup %s\n",
				total2, nslice, budget, len(pe), len(dext), cLast, nLaunch, gpuT.Round(time.Microsecond), el.Round(time.Microsecond), start.Sub(tJob).Round(time.Microsecond))
		}
		bWords.Release()
		bWoff.Release()
		bSlen.Release()
		bPs.Release()
		bPc.Release()
		bDext.Release()
		bDst.Release()
		bDcn.Release()
		bPe.Release()
		bPu.Release()
		bW.Release()
		bFull.Release()
		bEm.Release()
		bEv.Release()
		bSl.Release()
		ph[0] += tP1.Sub(tJob)
		ph[1] += tP2.Sub(tP1)
		ph[2] += tP3.Sub(tP2)
		ph[3] += start.Sub(tP3)
		ph[4] += el
		ph[5] += time.Since(start) - el
	}
	if *batch == "" {
		solve(args, umin, umax, endsPath)
		return
	}
	jobs := 0
	// A file's first open can take milliseconds (a virus scanner reads a newly written file on its first open), which
	// with many small jobs is more than the GPU work. So a few goroutines open every input file of the batch once,
	// ahead of the jobs.
	warm := func(lines []string) {
		seen := map[string]bool{}
		ch := make(chan string, 256)
		for i := 0; i < 8; i++ {
			go func() {
				for f := range ch {
					if st, err := os.Stat(f); err == nil && st.Size() < 4<<20 {
						os.ReadFile(f)
					}
				}
			}()
		}
		go func() {
			for _, l := range lines {
				f := strings.Split(l, "\t")
				for i, x := range f {
					if (i == 0 || i == 2 || i >= 5) && x != "" && x != "-" && !seen[x] {
						seen[x] = true
						ch <- x
					}
				}
			}
			close(ch)
		}()
	}
	raw, rerr := os.ReadFile(*batch)
	if rerr != nil {
		fail(rerr)
	}
	batchLines := strings.Split(strings.ReplaceAll(string(raw), "\r", ""), "\n")
	if !noWarm {
		warm(batchLines)
	}
	for _, l := range batchLines {
		if l == "" {
			continue
		}
		f := strings.Split(l, "\t")
		if len(f) < 6 {
			fail("bad batch line: " + l)
		}
		lo, e1 := strconv.Atoi(f[3])
		hi, e2 := strconv.Atoi(f[4])
		if e1 != nil || e2 != nil || lo < 1 || hi > 8 || lo > hi {
			fail("bad min/max in batch line: " + l)
		}
		ep := f[2]
		if ep == "-" {
			ep = ""
		}
		solve(append([]string{f[0], f[1]}, f[5:]...), &lo, &hi, &ep)
		jobs++
		fmt.Fprintf(os.Stderr, "gpusolve: batch job %d done\n", jobs)
	}
}
