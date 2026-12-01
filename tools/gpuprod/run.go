// gpuprod driver: one product from part files, or a job list of products (-batch).
//
//	gpuprod <targets.tsv> <out.tsv> <part1.txt> [part2.txt ...]      one product, longest part last
//	gpuprod -batch <targets.tsv> <out.tsv> <batch.txt>               many products, the `namehash batch` file format:
//	    one string per line (`<empty>` = empty string), a line \x01 ends a part, a line \x02 ends a product.
//
// Batch mode keeps the CUDA context, the compiled kernel and the target tables for the whole file; only the
// per-product string buffers are rebuilt. Products are reshaped for the GPU kernel:
//   - a short last part (< GPUPROD_SHORTLAST lines, default 2000) is folded with its neighbour when that pays for
//     the host work (foldPays: in practice only a last part under ~100 lines below a big prefix side; all of it if
//     the fold is <= 4M lines, else the neighbour is cut into chunks and every chunk x last runs as the last part
//     in turn). GPUPROD_FOLD=always folds whenever it is short, =never never;
//   - products up to GPUPROD_CPUMAX candidates (default 10000) are hashed on the host (one thread);
//   - more than 13 parts: leading parts are folded while the fold stays <= 4M lines (if no pair fits, the run stops
//     with an error: such a product has over 4e39 candidates).
//
// A name is written once per run, in both modes, even if several combinations or products reach it. Part lines over
// 255 bytes are skipped (counted in a warning at the end).
//
// GPUPROD_REST="120,30" pauses the GPU work for 30 s after every 120 s of GPU time. The host waits for the GPU
// asleep (CUDA_SCHED=block unless set): the same rate as spinning, without a CPU core at 100%. The full list of
// environment variables is in main.go.
package main

import (
	"bufio"
	"fmt"
	"math/bits"
	"os"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"

	"stingray/cuda"
)

const (
	maxHits          = 1 << 16
	shortLastDefault = 2000
	foldCap          = 4_000_000
	foldTarget       = 2_000_000
	lsplitEntries    = 6000 // last-part entries per GPU thread (see the split comment in gpu)
	// Products up to this many candidates are hashed on the host (one thread, ~22M/s) instead of the GPU (~1.4 ms of
	// setup per product). Measured on an RTX 4090, 150 products of 4k to 600k candidates, wall seconds: 300000 0.75,
	// 100000 0.38, 30000 0.26, 10000 0.23, 3000 0.22.
	cpuMaxDefault = 10000
)

type runner struct {
	targets          map[uint64]string
	tsize            uint64
	ctx              *cuda.Ctx
	kern             *cuda.Kernel
	bTab             *cuda.Buffer[uint64]
	bBm, bGbm        *cuda.Buffer[uint32]
	bN               *cuda.Buffer[uint32]
	bHp              *cuda.Buffer[uint64]
	bHl              *cuda.Buffer[uint32]
	lbmask, bmwords  uint32 // local bitmap: mask of its bit index, and its size in 32-bit words
	useGBM           uint32
	local            uint64
	maxHits          int
	launchLo         time.Duration // a launch shorter than this doubles the next one; over 4x this halves it
	out              *os.File
	quiet            bool
	found            int
	seen             map[string]bool
	skipped          int
	rate             float64 // work units per second (see workPerThread), measured
	gpuTime          time.Duration
	restEvery, restS float64
	sinceRest        float64
	cands            float64
	// GPUPROD_STATS=1: where the time went (host preparation, uploads, launches, hit handling)
	stLaunches                       int
	stPrep, stUpload, stLoop, stHits time.Duration
	stFold, stCPU                    time.Duration // batch mode: folding parts, products hashed on the host
	statsOn                          bool
}

func mk(err error) {
	if err != nil {
		fail(err)
	}
}

func newRunner(targetsPath, outPath string) *runner {
	r := &runner{targets: readTargets(targetsPath), seen: map[string]bool{}, rate: 2e10}
	if len(r.targets) == 0 {
		fail("no 64-bit targets")
	}
	r.statsOn = envOn("GPUPROD_STATS")
	if v := os.Getenv("GPUPROD_REST"); v != "" {
		p := strings.Split(v, ",")
		var e1, e2 error
		if len(p) == 2 {
			r.restEvery, e1 = strconv.ParseFloat(strings.TrimSpace(p[0]), 64)
			r.restS, e2 = strconv.ParseFloat(strings.TrimSpace(p[1]), 64)
		}
		if len(p) != 2 || e1 != nil || e2 != nil || r.restEvery < 0 || r.restS < 0 {
			fail(fmt.Sprintf("GPUPROD_REST=%q: want S,P (pause P seconds after every S seconds of GPU time), e.g. 120,30", v))
		}
	}
	// targets as V values: table + two bitmaps
	tsize := uint64(1)
	for tsize < uint64(len(r.targets))*4 {
		tsize <<= 1
	}
	r.tsize = tsize
	table := make([]uint64, tsize)
	lbits := envInt("GPUPROD_LBITS", 17)
	if lbits < 5 || lbits > 18 { // checked before the bitmap is made: out of range it would be empty or huge
		fail("GPUPROD_LBITS must be 5..18 (the local bitmap has to fit in a block's shared memory)")
	}
	useGBM := 1
	if os.Getenv("GPUPROD_GBM") == "0" {
		useGBM = 0
	}
	bitmap := make([]uint32, (1<<lbits)/32)
	gbitmap := make([]uint32, 1<<22)
	for t := range r.targets {
		v := preLast(t)
		slot := (v ^ (v >> 29)) & (tsize - 1)
		for table[slot] != 0 {
			slot = (slot + 1) & (tsize - 1)
		}
		table[slot] = v
		b := uint32(v & (1<<lbits - 1))
		bitmap[b>>5] |= 1 << (b & 31)
		gb := uint32((v >> 20) & 0x7ffffff)
		gbitmap[gb>>5] |= 1 << (gb & 31)
	}

	r.lbmask, r.bmwords, r.useGBM = uint32(1)<<lbits-1, uint32(1<<lbits)/32, uint32(useGBM)
	var err error
	// Wait for the GPU asleep, not spinning: the same rate (launches are ~0.2 s) and 0.1 s of CPU time per 3.5 s
	// run instead of 3.8 s (a core at 100%). CUDA_SCHED overrides (see tools/cuda).
	if os.Getenv("CUDA_SCHED") == "" {
		os.Setenv("CUDA_SCHED", "block")
	}
	r.ctx, err = cuda.Open()
	mk(err)
	mod, err := r.ctx.Module(kernelPTX)
	mk(err)
	r.kern, err = mod.Kernel("kmain")
	mk(err)
	r.bTab, err = cuda.NewBuffer(r.ctx, table, true)
	mk(err)
	r.bBm, err = cuda.NewBuffer(r.ctx, bitmap, true)
	mk(err)
	r.bGbm, err = cuda.NewBuffer(r.ctx, gbitmap, true)
	mk(err)
	r.bN, err = cuda.NewBuffer(r.ctx, make([]uint32, 1), true)
	mk(err)
	r.maxHits = envInt("GPUPROD_MAXHITS", maxHits) // hits kept per launch; a launch with more is redone in smaller ones
	if r.maxHits > 1<<28 {                         // the kernel counts hits in 32 bits; two host buffers of this size
		fail("GPUPROD_MAXHITS must be at most 268435456")
	}
	r.bHp, err = cuda.NewBuffer(r.ctx, make([]uint64, r.maxHits), false)
	mk(err)
	r.bHl, err = cuda.NewBuffer(r.ctx, make([]uint32, r.maxHits), false)
	mk(err)
	r.local = envBlock("GPUPROD_LOCAL", 512)
	r.launchLo = time.Duration(envInt("GPUPROD_LAUNCH_MS", 150)) * time.Millisecond
	r.out, err = os.OpenFile(outPath, os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	mk(err)
	return r
}

// hit writes a name whose hash is a target, once per run (two combinations of the parts can give the same string).
func (r *runner) hit(name string) {
	h := murmur64([]byte(name))
	if kind, ok := r.targets[h]; ok {
		if r.seen[name] {
			return
		}
		r.seen[name] = true
		fmt.Fprintf(r.out, "%s\t%016x\t%s\n", kind, h, name)
		fmt.Printf("%s\t%016x\t%s\n", kind, h, name)
		r.found++
	}
}

// cpu hashes a small product on the host.
func (r *runner) cpu(parts [][]string) {
	defer func(t time.Time) { r.stCPU += time.Since(t) }(time.Now())
	buf := make([]byte, 0, 1024)
	var rec func(k int)
	rec = func(k int) {
		if k == len(parts) {
			if _, ok := r.targets[murmur64(buf)]; ok {
				r.hit(string(buf))
			}
			return
		}
		n := len(buf)
		for _, s := range parts[k] {
			buf = append(buf[:n], s...)
			rec(k + 1)
		}
		buf = buf[:n]
	}
	rec(0)
}

// gpu runs one product: every concatenation of one string from each prefix part and one from last.
func (r *runner) gpu(prefix [][]string, last []string) {
	if len(prefix) == 0 {
		prefix = [][]string{{""}}
	}
	if len(prefix) > 12 {
		fail("at most 13 parts")
	}
	tPrep := time.Now()
	for i, ps := range prefix { // neighbouring threads then share the prefix alignment
		prefix[i] = sortByLen(ps)
	}
	var words []uint64
	var woff []uint32
	var slen []uint16 // 16 bits: a fold of leading parts (more than 13 parts) can pass 255 bytes
	var pstart, pcount []uint32
	total := uint64(1)
	for _, ps := range prefix {
		pstart = append(pstart, uint32(len(woff)))
		pcount = append(pcount, uint32(len(ps)))
		for _, s := range ps {
			woff = append(woff, uint32(len(words)))
			if len(s) > 65535 {
				fail("prefix string over 65535 bytes")
			}
			slen = append(slen, uint16(len(s)))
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

	// last part: sorted by length, grouped, pre-mixed per alignment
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
	cands := float64(total) * float64(len(last))
	r.cands += cands
	if !r.quiet {
		fmt.Fprintf(os.Stderr, "gpuprod: %d parts, %.3fG candidates, %d targets, %d length groups in the last part\n",
			len(prefix)+1, cands/1e9, len(r.targets), len(gstart))
	}

	tUpload := time.Now()
	r.stPrep += tUpload.Sub(tPrep)
	bWords, err := cuda.NewBuffer(r.ctx, words, true)
	mk(err)
	bWoff, err := cuda.NewBuffer(r.ctx, append(woff, 0), true)
	mk(err)
	bSlen, err := cuda.NewBuffer(r.ctx, append(slen, 0), true)
	mk(err)
	bPs, err := cuda.NewBuffer(r.ctx, pstart, true)
	mk(err)
	bPc, err := cuda.NewBuffer(r.ctx, pcount, true)
	mk(err)
	bGs, err := cuda.NewBuffer(r.ctx, gstart, true)
	mk(err)
	bGc, err := cuda.NewBuffer(r.ctx, gcount, true)
	mk(err)
	bGl, err := cuda.NewBuffer(r.ctx, glen, true)
	mk(err)
	bLd, err := cuda.NewBuffer(r.ctx, ldata, true)
	mk(err)
	bLb, err := cuda.NewBuffer(r.ctx, lbase, true)
	mk(err)
	bLm, err := cuda.NewBuffer(r.ctx, lmeta, true)
	mk(err)
	defer func() {
		bWords.Release()
		bWoff.Release()
		bSlen.Release()
		bPs.Release()
		bPc.Release()
		bGs.Release()
		bGc.Release()
		bGl.Release()
		bLd.Release()
		bLb.Release()
		bLm.Release()
	}()

	r.stUpload += time.Since(tUpload)
	nprefix := uint32(len(prefix))
	// Split every last-part length group into lsplit slices; a thread is (slice, prefix), slice-major, so the threads
	// running at one time all read the same slice of the last part and it stays in the GPU's cache (prefix-major
	// order reads every slice at once: 75k prefixes x 1.5M run at 64 GH/s that way, 222 slice-major).
	// Measured on an RTX 4090, entries per thread -> GH/s: 1.5M last part: 190k 105, 100k 120, 50k 169,
	// 25k 178, 12.5k 202, 5k 216, 2.5k 196, 1.25k 194, 500 163; 26k last part: 26k 187, 13k 192, 6.6k 200, 3.3k 191,
	// 1.7k 186, 830 166. Too few entries per thread and the per-thread prefix work dominates. Also keep >= ~1M
	// threads for tiny prefix sides (395 folders x 15M names), with >= 512 entries per thread.
	lsplit := (uint64(len(last)) + lsplitEntries/2) / lsplitEntries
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
	if v := envInt("GPUPROD_LSPLIT", 0); v > 0 {
		lsplit = uint64(v)
	}
	hi, threads := bits.Mul64(total, lsplit)
	if hi != 0 {
		fail("thread count overflow")
	}
	if lsplit > 1 && !r.quiet {
		fmt.Fprintf(os.Stderr, "gpuprod: %d prefixes: last part split %dx across threads\n", total, lsplit)
	}
	// First launch: 1<<14 threads for a single product. In batch mode start from the measured rate so a
	// file of many medium products doesn't spend its time ramping up; work per thread = last-part entries + the
	// prefix hashing (once per length group).
	workPerThread := float64(len(last))/float64(lsplit) + 16*float64(len(gstart)) + 32
	chunk := uint64(1 << 14)
	if r.quiet {
		want := r.rate * 0.1 / workPerThread
		for float64(chunk)*2 <= want && chunk < 1<<30 {
			chunk *= 2
		}
	}
	start := time.Now()
	lastReport := start
	idx := make([]int, len(prefix))
	for base := uint64(0); base < threads; {
		n := chunk
		if base+n > threads {
			n = threads - base
		}
		r.bN.Items[0] = 0
		mk(r.bN.Write())
		t0 := time.Now()
		mk(r.kern.Launch(n, r.local, int(r.bmwords)*4, bWords, bWoff, bSlen, bPs, bPc, bGs, bGc, bGl,
			bLd, bLb, bLm, r.bTab, r.bBm, r.bGbm, r.bN, r.bHp, r.bHl,
			base, threads, nprefix, uint32(len(gstart)), r.tsize-1, uint32(r.maxHits), uint32(lsplit),
			r.lbmask, r.bmwords, r.useGBM, total))
		mk(r.ctx.Sync())
		dt := time.Since(t0)
		r.gpuTime += dt
		r.stLaunches++
		tHits := time.Now()
		r.sinceRest += dt.Seconds()
		if n >= 1<<14 && dt > 20*time.Millisecond { // big enough to be a fair sample
			obs := float64(n) * workPerThread / dt.Seconds()
			r.rate = 0.7*r.rate + 0.3*obs
		}
		mk(r.bN.Read())
		nh := int(r.bN.Items[0])
		if nh > r.maxHits {
			if n > 1 { // more hits than the hit buffers hold: redo this range in smaller launches, nothing is lost
				chunk = n / 4
				if chunk == 0 {
					chunk = 1
				}
				continue
			}
			fmt.Fprintf(os.Stderr, "gpuprod: warning: %d hits in one GPU thread, only %d kept\n", nh, r.maxHits)
			nh = r.maxHits
		}
		if nh > 0 {
			mk(r.bHp.ReadN(0, nh))
			mk(r.bHl.ReadN(0, nh))
			for i := 0; i < nh; i++ {
				q := r.bHp.Items[i]
				for p := len(prefix) - 1; p >= 0; p-- {
					c := uint64(len(prefix[p]))
					idx[p] = int(q % c)
					q /= c
				}
				var sb strings.Builder
				for p := range prefix {
					sb.WriteString(prefix[p][idx[p]])
				}
				sb.WriteString(lastSorted[r.bHl.Items[i]])
				r.hit(sb.String())
			}
		}
		r.stHits += time.Since(tHits)
		base += n
		if dt < r.launchLo && chunk < 1<<30 && nh < r.maxHits/8 {
			chunk *= 2
		} else if dt > 4*r.launchLo && chunk > 64 {
			chunk /= 2
		}
		if r.restEvery > 0 && r.sinceRest >= r.restEvery {
			fmt.Fprintf(os.Stderr, "gpuprod: rest %.0fs after %.0fs of GPU time\n", r.restS, r.sinceRest)
			time.Sleep(time.Duration(r.restS * float64(time.Second)))
			r.sinceRest = 0
		}
		if !r.quiet && time.Since(lastReport) > 10*time.Second {
			done := float64(base) / float64(lsplit) * float64(len(last))
			el := time.Since(start).Seconds()
			fmt.Fprintf(os.Stderr, "gpuprod: %.1f%%  %.2f GH/s  %d hits\n", 100*float64(base)/float64(threads), done/el/1e9, r.found)
			lastReport = time.Now()
		}
	}
	r.stLoop += time.Since(start)
	if !r.quiet {
		el := time.Since(start)
		fmt.Fprintf(os.Stderr, "gpuprod: done %s, %.2f GH/s, %d hits\n", el.Round(time.Second), cands/el.Seconds()/1e9, r.found)
	}
}

// stats prints the GPUPROD_STATS line: rate = candidates per second of `wall` in G/s.
func (r *runner) stats(wall time.Duration) {
	if !r.statsOn {
		return
	}
	fmt.Fprintf(os.Stderr, "gpuprod: STATS rate=%.3f launches=%d gpu=%.3fs loop=%.3fs prep=%.3fs upload=%.3fs hits=%.3fs fold=%.3fs hostprod=%.3fs wall=%.3fs cpu=%.3fs\n",
		r.cands/wall.Seconds()/1e9, r.stLaunches, r.gpuTime.Seconds(), r.stLoop.Seconds(), r.stPrep.Seconds(),
		r.stUpload.Seconds(), r.stHits.Seconds(), r.stFold.Seconds(), r.stCPU.Seconds(), wall.Seconds(), cpuSeconds())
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

// sortByLen returns a copy of in sorted by length, stable (a counting sort: sort.SliceStable took most of the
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

func (r *runner) cross(a, b []string) []string {
	defer func(t time.Time) { r.stFold += time.Since(t) }(time.Now())
	out := make([]string, 0, len(a)*len(b))
	for _, x := range a {
		for _, y := range b {
			out = append(out, x+y)
		}
	}
	return out
}

// foldPays reports whether folding the last part b of a product into its neighbour a is worth it. Folding builds
// len(a)*len(b) strings on the host and makes every candidate's last part longer (more blocks to mix per
// candidate); not folding makes every GPU thread rehash its prefix once per length group of b for only len(b)
// candidates. Per combination of the parts before b:
//
//	not folded: groups(b) * prefix words * 1.8e-12 s  +  len(b) * 3.5e-12 s
//	folded:     len(b) * 6.7e-12 s                    +  len(b) * 1e-7 s / (combinations of the parts before a)
//
// Constants measured on an RTX 4090 and a 32-thread host: 5176 folders x 26487 names (~11 words) x N
// suffix words, 15k targets. GPU seconds not folded / folded, and wall seconds: N=3 0.008/0.004, 0.013/0.015;
// N=10 0.023/0.011, 0.028/0.039; N=30 0.040/0.031, 0.046/0.113; N=100 0.070/0.088, 0.077/0.355;
// N=300 0.146/0.260, 0.154/1.03; N=1000 0.444/0.818, 0.468/3.48. So a last part of ~100 lines or more is never
// folded, and a shorter one only under a big enough prefix side. GPUPROD_FOLD=always folds whenever the last part
// is under GPUPROD_SHORTLAST lines, GPUPROD_FOLD=never folds nothing.
func foldPays(parts [][]string) bool {
	switch os.Getenv("GPUPROD_FOLD") {
	case "always":
		return true
	case "never":
		return false
	}
	b := parts[len(parts)-1]
	before := 1.0 // combinations of the parts before a
	words := 0.0  // average prefix length ahead of b, in 8-byte words
	for i, p := range parts[:len(parts)-1] {
		if i < len(parts)-2 {
			before *= float64(len(p))
		}
		sum := 0
		for _, s := range p {
			sum += len(s)
		}
		words += float64(sum) / float64(len(p)) / 8
	}
	var seen [256]bool
	groups := 0.0
	for _, s := range b {
		if !seen[len(s)&255] {
			seen[len(s)&255] = true
			groups++
		}
	}
	return groups*words*1.8e-12 > float64(len(b))*(3.5e-12+1e-7/before)
}

// product runs one product of a batch file, reshaped for the kernel. -> (candidates, ran on the GPU)
func (r *runner) product(parts [][]string, cpuMax float64) (float64, bool) {
	shortLast := envInt("GPUPROD_SHORTLAST", shortLastDefault) // fold the last part with its neighbour while it is shorter than this
	n := 1.0
	for i, p := range parts {
		keep := p[:0:0]
		for _, s := range p {
			if len(s) <= 255 {
				keep = append(keep, s)
			} else {
				r.skipped++
			}
		}
		parts[i] = keep
		n *= float64(len(keep))
	}
	if n == 0 {
		return 0, false
	}
	if n <= cpuMax {
		r.cpu(parts)
		return n, false
	}
	// a short last part: fold it with its neighbour while the fold stays small and pays for itself
	for len(parts) >= 2 {
		a, b := parts[len(parts)-2], parts[len(parts)-1]
		if len(b) >= shortLast || len(a)*len(b) > foldCap || !foldPays(parts) {
			break
		}
		parts = append(parts[:len(parts)-2:len(parts)-2], r.cross(a, b))
	}
	// too many parts for the kernel: fold leading parts
	for len(parts) > 13 {
		best := -1
		for i := 0; i+1 < len(parts)-1; i++ {
			if len(parts[i])*len(parts[i+1]) <= foldCap && (best < 0 || len(parts[i])*len(parts[i+1]) < len(parts[best])*len(parts[best+1])) {
				best = i
			}
		}
		if best < 0 {
			// Every neighbouring pair before the last part is over foldCap lines, so the product has more than
			// foldCap^6 (~4e39) candidates: no device finishes it, and hashing it on the host would never end.
			sizes := make([]string, len(parts))
			for i, p := range parts {
				sizes[i] = strconv.Itoa(len(p))
			}
			fail(fmt.Sprintf("batch product with %d parts (lines: %s; %.3g candidates) cannot run: the GPU kernel takes at "+
				"most 13 parts and no two neighbouring parts (before the last) multiply to %d lines or fewer, so none can "+
				"be joined. A product this large cannot finish anyway; give it at most 13 parts, or neighbouring parts "+
				"whose line counts multiply to at most %d", len(parts), strings.Join(sizes, " x "), n, foldCap, foldCap))
		}
		m := r.cross(parts[best], parts[best+1])
		parts = append(append(append([][]string{}, parts[:best]...), m), parts[best+2:]...)
	}
	last := parts[len(parts)-1]
	if len(parts) >= 2 && len(last) < shortLast && foldPays(parts) {
		// still short (the neighbour is big): cut the neighbour into chunks, each chunk x last is the last part in turn
		nb := parts[len(parts)-2]
		step := foldTarget / len(last)
		if step < 1 {
			step = 1
		}
		for i := 0; i < len(nb); i += step {
			j := i + step
			if j > len(nb) {
				j = len(nb)
			}
			r.gpu(append([][]string{}, parts[:len(parts)-2]...), r.cross(nb[i:j], last))
		}
		return n, true
	}
	r.gpu(append([][]string{}, parts[:len(parts)-1]...), last)
	return n, true
}

func runBatch(targets, out, path string) {
	r := newRunner(targets, out)
	r.quiet = true
	cpuMax := float64(envInt("GPUPROD_CPUMAX", cpuMaxDefault))
	f, err := os.Open(path)
	mk(err)
	defer f.Close()
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 1<<26)
	t0 := time.Now()
	lastReport := t0
	var parts [][]string
	var cur []string
	jobs, onGPU := 0, 0
	total := 0.0
	flush := func() {
		if len(cur) > 0 {
			parts = append(parts, cur)
			cur = nil
		}
		if len(parts) > 0 {
			n, g := r.product(parts, cpuMax)
			jobs++
			total += n
			if g {
				onGPU++
			}
			if time.Since(lastReport) > 10*time.Second {
				fmt.Fprintf(os.Stderr, "gpuprod: %d products (%d on the GPU), %.3fG candidates, %d hits, %s\n",
					jobs, onGPU, total/1e9, r.found, time.Since(t0).Round(time.Second))
				lastReport = time.Now()
			}
		}
		parts = nil
	}
	for sc.Scan() {
		l := strings.TrimRight(sc.Text(), "\r")
		switch l {
		case "\x01":
			parts = append(parts, cur) // an empty part makes the product empty
			cur = nil
		case "\x02":
			flush()
		case "<empty>":
			cur = append(cur, "")
		default:
			cur = append(cur, l)
		}
	}
	mk(sc.Err())
	flush()
	if r.skipped > 0 {
		fmt.Fprintf(os.Stderr, "gpuprod: warning: %d part lines over 255 bytes were skipped\n", r.skipped)
	}
	fmt.Printf("batch done %v: %d products (%d on the GPU, GPU time %v), %.0f candidates, %d hits\n",
		time.Since(t0).Round(time.Millisecond), jobs, onGPU, r.gpuTime.Round(time.Millisecond), total, r.found)
	r.cands = total
	r.stats(time.Since(t0))
}

func main() {
	args := os.Args[1:]
	if len(args) == 4 && args[0] == "-batch" {
		runBatch(args[1], args[2], args[3])
		return
	}
	if len(args) < 3 || strings.HasPrefix(args[0], "-") {
		fmt.Fprintln(os.Stderr, "usage: gpuprod <targets.tsv> <out.tsv> <part1.txt> [part2.txt ...]  (longest part last)")
		fmt.Fprintln(os.Stderr, "       gpuprod -batch <targets.tsv> <out.tsv> <batch.txt>")
		os.Exit(2)
	}
	r := newRunner(args[0], args[1])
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
	r.gpu(parts[:len(parts)-1], parts[len(parts)-1])
	r.stats(r.stLoop)
}
