// gpukey: GPU sweep of short names against 32-bit ("thin") ids: the top half of MurmurHash64A (seed 0).
//
//	gpukey [-prefix a,b] [-suffix x,y] [-min N] [-max N] [-charset S] [-vocab FILE] <targets.tsv>
//
// A candidate is  <prefix><n characters of -charset><suffix>, for every n in -min..-max. targets.tsv: one id per line as
// 8 hex digits, optionally followed by a tab and a label. Kit ids and display-name keys (<set id>_name) are such ids.
//
// A 32-bit id has only 4.3e9 values, so wrong candidates match by chance: about candidates x targets / 4.3e9 per
// run (printed up front). With -vocab, a match is marked READABLE when the swept part splits on "_" into words of the
// vocabulary or numbers of up to 4 digits. Matches go to stdout as  id<TAB>name<TAB>label<TAB>READABLE-or-empty;
// when a (prefix, length, suffix) combination expects 200 or more chance matches, only the readable ones are printed.
//
// Limits: the prefix tail (the prefix's bytes after its last full 8-byte block, which the host does not pre-hash) plus
// the swept characters plus the suffix must fit in 64 bytes, a suffix in 40, and charset size ^ -max must be under
// 2^63 (the GPU numbers candidates with a 64-bit index).
//
// Environment (all optional; an integer variable that is set but not an integer is an error):
//
//	GPUKEY_SPREAD=N    target bitmap bits per target (default 256)
//	GPUKEY_MAXBITS=N   largest target bitmap, in bits (default 524288 = 64 KB; at most 2^31)
//	GPUKEY_BLOCK=N     threads per block, 1..1024 (default 256; anything else is an error)
//	GPUKEY_STATS=1     print the launch count and bitmap size at the end (default off)
//	CUDA_SCHED         how the host waits for the GPU (see tools/cuda/cuda.go)
//
// Build: go build -o gpukey.exe .   (pure Go; the kernel is kernel.cu, compiled to kernel.ptx by
// tools/cuda/mkptx.py and embedded). Runs on NVIDIA GPUs through the CUDA driver.
package main

import (
	"bufio"
	_ "embed"
	"flag"
	"fmt"
	"math"
	"os"
	"sort"
	"strconv"
	"strings"
	"time"

	"stingray/cuda"
)

const mConst = 0xc6a4a7935bd1e995

func mixk(k uint64) uint64 { k *= mConst; k ^= k >> 47; k *= mConst; return k }
func le64(b []byte) uint64 {
	var v uint64
	for i := len(b) - 1; i >= 0; i-- {
		v = v<<8 | uint64(b[i])
	}
	return v
}
func murmur64(b []byte) uint64 {
	h := uint64(len(b)) * mConst
	nb := len(b) / 8
	for i := 0; i < nb; i++ {
		h = (h ^ mixk(le64(b[8*i:8*i+8]))) * mConst
	}
	if t := b[8*nb:]; len(t) > 0 {
		h = (h ^ le64(t)) * mConst
	}
	h ^= h >> 47
	h *= mConst
	h ^= h >> 47
	return h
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

func fail(err any) { fmt.Fprintln(os.Stderr, "gpukey:", err); os.Exit(1) }

//go:embed kernel.ptx
var kernelPTX []byte

func main() {
	stats := envOn("GPUKEY_STATS")
	prefixes := flag.String("prefix", "", "comma-separated beginnings")
	suffixes := flag.String("suffix", "", "comma-separated endings")
	nmin := flag.Int("min", 1, "fewest swept characters")
	nmax := flag.Int("max", 6, "most swept characters")
	charset := flag.String("charset", "abcdefghijklmnopqrstuvwxyz0123456789_", "characters to sweep")
	vocabPath := flag.String("vocab", "", "word list for marking matches READABLE")
	flag.Parse()
	if flag.NArg() != 1 || *nmin < 1 || *nmax > 12 || *nmin > *nmax {
		fail("usage: gpukey [-prefix a,b] [-suffix x,y] [-min N] [-max N] [-charset S] [-vocab FILE] <targets.tsv>")
	}
	labels := map[uint32]string{}
	fh, err := os.Open(flag.Arg(0))
	if err != nil {
		fail(err)
	}
	sc := bufio.NewScanner(fh)
	for sc.Scan() {
		p := strings.SplitN(strings.TrimRight(sc.Text(), "\r\n"), "\t", 2)
		if len(p[0]) != 8 {
			continue
		}
		v, err := strconv.ParseUint(p[0], 16, 32)
		if err != nil {
			continue
		}
		lab := ""
		if len(p) > 1 {
			lab = p[1]
		}
		labels[uint32(v)] = lab
	}
	if err := sc.Err(); err != nil {
		fail(fmt.Errorf("%s: %w", flag.Arg(0), err))
	}
	fh.Close()
	if len(labels) == 0 {
		fail("no 32-bit targets")
	}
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
	bmSpread := envInt("GPUKEY_SPREAD", 256)
	bmMax := envInt("GPUKEY_MAXBITS", 1<<19)
	if bmMax > 1<<31 { // the bitmap size is a 32-bit power of two
		fail("GPUKEY_MAXBITS must be at most 2147483648")
	}
	local := uint64(256)
	if s := os.Getenv("GPUKEY_BLOCK"); s != "" {
		v, err := strconv.Atoi(s)
		if err != nil || v < 1 || v > 1024 {
			fail(fmt.Sprintf("GPUKEY_BLOCK=%q: threads per block must be 1..1024", s))
		}
		local = uint64(v)
	}
	tg := make([]uint32, 0, len(labels))
	for v := range labels {
		tg = append(tg, v)
	}
	sort.Slice(tg, func(i, j int) bool { return tg[i] < tg[j] })
	// Bitmap over the low bits of the id: a candidate that misses it (nearly all) is done after one small read; the
	// others go on to a binary search in the sorted targets. 2^16 bits, more with many targets (about 256 bits per
	// target), but never over 2^19 bits = 64 KB: a larger bitmap falls out of the GPU's first-level cache and the
	// whole sweep runs 2-4x slower (measured), which costs more than the extra binary searches.
	bmBits := uint32(1 << 16)
	for uint64(bmBits) < uint64(len(tg))*uint64(bmSpread) && bmBits < uint32(bmMax) {
		bmBits <<= 1
	}
	bm := make([]uint32, bmBits/32)
	for _, v := range tg {
		ix := v & (bmBits - 1)
		bm[ix>>5] |= 1 << (ix & 31)
	}
	vocab := map[string]bool{}
	if *vocabPath != "" {
		vf, err := os.Open(*vocabPath)
		if err != nil {
			fail(err)
		}
		vs := bufio.NewScanner(vf)
		for vs.Scan() {
			if w := strings.TrimSpace(vs.Text()); w != "" {
				vocab[strings.ToLower(w)] = true
			}
		}
		if err := vs.Err(); err != nil {
			fail(fmt.Errorf("%s: %w", *vocabPath, err))
		}
		vf.Close()
	}
	readable := func(x string) bool {
		if len(vocab) == 0 {
			return false
		}
		for _, w := range strings.Split(x, "_") {
			if w == "" {
				continue
			}
			if len(w) <= 4 && strings.Trim(w, "0123456789") == "" {
				continue
			}
			if !vocab[w] {
				return false
			}
		}
		return true
	}
	cs := []byte(*charset)
	if len(cs) == 0 {
		fail("empty -charset")
	}
	// the candidate count of the longest sweep must fit 64 bits (the GPU numbers candidates with a 64-bit index)
	if math.Pow(float64(len(cs)), float64(*nmax)) >= 1<<63 {
		fail(fmt.Sprintf("%d characters ^ %d is over 2^63 candidates: use a smaller -max or -charset", len(cs), *nmax))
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
	kern, err := mod.Kernel("kkey")
	if err != nil {
		fail(err)
	}
	mk := func(err error) {
		if err != nil {
			fail(err)
		}
	}
	const maxHits = 1 << 22
	bN, err := cuda.NewBuffer(ctx, make([]uint32, 1), true)
	mk(err)
	bHi, err := cuda.NewBuffer(ctx, make([]uint64, maxHits), false)
	mk(err)
	bHv, err := cuda.NewBuffer(ctx, make([]uint32, maxHits), false)
	mk(err)
	bCs, err := cuda.NewBuffer(ctx, append([]byte{}, cs...), true)
	mk(err)
	bBm, err := cuda.NewBuffer(ctx, bm, true)
	mk(err)
	bTg, err := cuda.NewBuffer(ctx, tg, true)
	mk(err)
	bTmpl, err := cuda.NewBuffer(ctx, make([]uint64, 8), true)
	mk(err)

	start := time.Now()
	var grand float64
	nRead, nChance := 0, 0
	nLaunch := 0
	// candidates per launch: starts small, grows while a launch takes under 100 ms (a launch has fixed costs on both
	// sides, so short launches waste time), shrinks when one takes over 500 ms or the hit buffer overflows
	perLaunch := uint64(1 << 26)
	for _, pre := range strings.Split(*prefixes, ",") {
		for _, suf := range strings.Split(*suffixes, ",") {
			if len(suf) > 40 {
				fail("suffix too long")
			}
			for n := *nmin; n <= *nmax; n++ {
				L := len(pre) + n + len(suf)
				h0 := uint64(L) * mConst
				nb := len(pre) / 8
				for i := 0; i < nb; i++ {
					h0 = (h0 ^ mixk(le64([]byte(pre[8*i:8*i+8])))) * mConst
				}
				pendB := []byte(pre[8*nb:])
				if len(pendB)+n+len(suf) > 64 {
					fail("candidate too long")
				}
				// the candidate's bytes after the prefix's full blocks, as 8 words, zero where the swept characters go
				var tb [64]byte
				copy(tb[:], pendB)
				copy(tb[len(pendB)+n:], suf)
				for i := range bTmpl.Items {
					bTmpl.Items[i] = le64(tb[8*i : 8*i+8])
				}
				mk(bTmpl.Write())
				// the GPU thread loops the last kin characters itself (kernel.cu); threads = charset^(n-kin)
				kin := min(n, 2)
				inner := uint64(1)
				for i := 0; i < kin; i++ {
					inner *= uint64(len(cs))
				}
				threads := uint64(1)
				for i := 0; i < n-kin; i++ {
					threads *= uint64(len(cs))
				}
				total := threads * inner
				expect := float64(total) * float64(len(tg)) / 4294967296.0
				grand += float64(total)
				showAll := expect < 200
				t0 := time.Now()
				matches, shown := 0, 0
				for base := uint64(0); base < threads; {
					c := max(perLaunch/inner, 1)
					if base+c > threads {
						c = threads - base
					}
					bN.Items[0] = 0
					mk(bN.Write())
					tl := time.Now()
					// argument sizes follow kkey's parameters in kernel.cu: uint32 for uint, uint64 for ulong
					mk(kern.Launch(c, local, 0, uint64(h0), bTmpl, uint32(len(pendB)), uint32(L-8*nb), uint32(n), uint32(kin),
						bCs, uint32(len(cs)), bBm, uint32(bmBits-1), bTg, uint32(len(tg)), bN, bHi, bHv,
						uint32(maxHits), uint64(base), uint64(base+c)))
					mk(bN.Read()) // waits for the kernel
					dt := time.Since(tl)
					nLaunch++
					nh := int(bN.Items[0])
					if nh > maxHits {
						if c > 1 {
							perLaunch = max(c*inner/4, inner)
							continue
						}
						fmt.Fprintf(os.Stderr, "gpukey: warning: %d matches from one GPU thread, %d kept\n", nh, maxHits)
						nh = maxHits
					}
					if nh > 0 {
						mk(bHi.ReadN(0, nh))
						mk(bHv.ReadN(0, nh))
						for i := 0; i < nh; i++ {
							q := bHi.Items[i]
							x := make([]byte, n)
							for j := n - 1; j >= 0; j-- {
								x[j] = cs[q%uint64(len(cs))]
								q /= uint64(len(cs))
							}
							name := pre + string(x) + suf
							if uint32(murmur64([]byte(name))>>32) != bHv.Items[i] {
								continue
							}
							matches++
							rd := readable(string(x))
							if rd {
								nRead++
							} else {
								nChance++
							}
							if rd || showAll {
								shown++
								tag := ""
								if rd {
									tag = "READABLE"
								}
								fmt.Printf("%08x\t%s\t%s\t%s\n", bHv.Items[i], name, labels[bHv.Items[i]], tag)
							}
						}
					}
					base += c
					if dt < 100*time.Millisecond && perLaunch < 1<<40 && nh < maxHits/4 {
						perLaunch *= 2
					} else if dt > 500*time.Millisecond && perLaunch > 1<<20 {
						perLaunch /= 2
					}
				}
				fmt.Fprintf(os.Stderr, "%q + %d + %q: %.3g candidates, %d matches (about %.3g expected by chance), %d shown, %s\n",
					pre, n, suf, float64(total), matches, expect, shown, time.Since(t0).Round(time.Millisecond))
			}
		}
	}
	if stats {
		fmt.Fprintf(os.Stderr, "gpukey: stats %d launches, bitmap %d bits\n", nLaunch, bmBits)
	}
	fmt.Fprintf(os.Stderr, "gpukey: done, %.3g candidates, %d readable matches, %d others, %s\n", grand, nRead, nChance,
		time.Since(start).Round(time.Millisecond))
}
