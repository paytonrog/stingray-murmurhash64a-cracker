// gpupeel: GPU "two-place peel" for sibling kits whose names have the same length and differ in exactly two blocks:
// an early block (anything) and the LAST full block before a known tail.
//
//	gpupeel -tail T -last L [-charset S] [-m 1,2,3] [-iters N] <kits.tsv>
//
// -tail and -last are required (they depend on the name family): -tail is the known text between the last full block
// and the ending word (may be given empty: -tail ""); -last is the known end of the last block, 4 to 8 characters, or
// empty (-last "") when the kits differ in the early block only and the last block is shared.
//
// kits.tsv: kit<TAB>hash<TAB>ending word, one row per (kit, name length); every kit needs the same ending words.
// Each name is  <shared text> <early block, differs per kit> <m shared blocks> <last block> <tail><word>.
// The last block is (8 - len(last)) unknown characters followed by the known text -last; the unknown characters are
// enumerated for every kit (charset^(unknown*kits) work items).
//
// For a kit and a length L, T(L) = state before the last block (known once the last block is fixed). Undoing the m
// shared blocks U:  x = T; for each U: x = (x*MINV) ^ U;  x = x*MINV  gives  S_pre(L) ^ f(early block of the kit),
// and S_pre(L) is the same for every kit. So x_A(L) ^ x_B(L) must not depend on L: with 3 lengths that is 128 bits of
// equations per extra kit for 64*m unknown bits, solved bit by bit on the GPU. A solution's U values are the mixed
// forms of the m shared blocks, i.e. 8*m characters of the real name; they are reported when they are name characters.
//
// Environment (all optional; an integer variable that is set but not an integer is an error):
//
//	GPUPEEL_QUICK=N   search steps per work item in the first pass; items still searching after N steps are rerun
//	                  with the full -iters in a second pass (default 2048; 0 = one full pass)
//	GPUPEEL_BLOCK=N   threads per block, 1..1024 (default 256; anything else is an error)
//	GPUPEEL_STATS=1   print the launch count at the end (default off)
//	CUDA_SCHED        how the host waits for the GPU (see tools/cuda/cuda.go)
//
// Build: go build -o gpupeel.exe .   (pure Go; the kernel code is kernel.cu, compiled to kernel.ptx by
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
)

func mixk(k uint64) uint64   { k *= mConst; k ^= k >> 47; k *= mConst; return k }
func unmixk(k uint64) uint64 { k *= mInv; k ^= k >> 47; k *= mInv; return k }
func unxs(x uint64) uint64   { return x ^ (x >> 47) }
func le64(b []byte) uint64 {
	var v uint64
	for i := len(b) - 1; i >= 0; i-- {
		v = v<<8 | uint64(b[i])
	}
	return v
}

// state before the known text rest (which starts on a block boundary)
func back(h uint64, rest []byte) uint64 {
	h = unxs(h)
	h *= mInv
	h = unxs(h)
	nb := len(rest) / 8
	if t := rest[8*nb:]; len(t) > 0 {
		h = (h * mInv) ^ le64(t)
	}
	for i := nb - 1; i >= 0; i-- {
		h = (h * mInv) ^ mixk(le64(rest[8*i:8*i+8]))
	}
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

func fail(err any) { fmt.Fprintln(os.Stderr, "gpupeel:", err); os.Exit(1) }

//go:embed kernel.ptx
var kernelPTX []byte

func main() {
	stats := envOn("GPUPEEL_STATS")
	tail := flag.String("tail", "", "known text between the last full block and the ending word (required; may be empty)")
	last := flag.String("last", "", "known end of the last block, 4 to 8 characters (the characters before it are enumerated per kit), "+
		"or empty when the last block is shared (required)")
	charset := flag.String("charset", "abcdefghijklmnopqrstuvwxyz0123456789_/", "characters to enumerate")
	mList := flag.String("m", "1,2,3", "numbers of shared blocks between the two differing blocks to try")
	iters := flag.Uint("iters", 1<<14, "search steps per work item before it is given up")
	flag.Parse()
	given := map[string]bool{}
	flag.Visit(func(f *flag.Flag) { given[f.Name] = true })
	if flag.NArg() != 1 || !given["tail"] || !given["last"] {
		fmt.Fprintln(os.Stderr, "usage: gpupeel -tail T -last L [-charset S] [-m 1,2,3] [-iters N] <kits.tsv>")
		fmt.Fprintln(os.Stderr, "  -tail and -last are required; -last \"\" means the last block is shared (the kits differ in one early block only)")
		os.Exit(2)
	}
	type row struct {
		h uint64
		w string
	}
	kits := map[string][]row{}
	fh, err := os.Open(flag.Arg(0))
	if err != nil {
		fail(err)
	}
	sc := bufio.NewScanner(fh)
	bad := 0
	for sc.Scan() {
		p := strings.Split(strings.TrimRight(sc.Text(), "\r\n"), "\t")
		if len(p) < 3 {
			if strings.TrimSpace(p[0]) != "" {
				bad++
			}
			continue
		}
		h, err := strconv.ParseUint(p[1], 16, 64)
		if err != nil {
			bad++
			continue
		}
		kits[p[0]] = append(kits[p[0]], row{h, p[2]})
	}
	if err := sc.Err(); err != nil {
		fail(fmt.Errorf("%s: %w", flag.Arg(0), err))
	}
	fh.Close()
	if bad > 0 {
		fmt.Fprintf(os.Stderr, "gpupeel: warning: %d lines without kit, hex hash and ending word skipped\n", bad)
	}
	var names []string
	for n := range kits {
		names = append(names, n)
	}
	sort.Strings(names)
	nk := len(names)
	if nk < 2 || nk > 4 {
		fail("need 2 to 4 kits")
	}
	for _, n := range names {
		sort.Slice(kits[n], func(i, j int) bool { return len(kits[n][i].w) < len(kits[n][j].w) })
	}
	nl := len(kits[names[0]])
	if nl < 2 || nl > 4 {
		fail("need 2 to 4 name lengths per kit")
	}
	cs := []byte(*charset)
	inCs := map[byte]bool{}
	for _, c := range cs {
		inCs[c] = true
	}
	nu := 8 - len(*last)
	noLast := *last == ""
	if !noLast && (nu < 0 || nu > 4) {
		fail("-last must be 4 to 8 characters, or empty (the kits then differ in one early block only and the last block is shared)")
	}
	if noLast {
		nu = 0
	}
	var known uint64
	for i, c := range []byte(*last) {
		known |= uint64(c) << (8 * (nu + i))
	}
	E := make([]uint64, 16)
	for k, n := range names {
		if len(kits[n]) != nl {
			fail("every kit needs the same number of rows")
		}
		for l, r := range kits[n] {
			if r.w != kits[names[0]][l].w {
				fail("every kit needs the same ending words")
			}
			E[k*nl+l] = back(r.h, []byte(*tail+r.w))
		}
	}
	total := uint64(1)
	for i := 0; i < nu*nk; i++ {
		hi, lo := bits.Mul64(total, uint64(len(cs)))
		if hi != 0 {
			fail(fmt.Sprintf("%d characters ^ (%d unknown x %d kits) work items is over 2^64: use a longer -last, "+
				"fewer kits or a smaller -charset", len(cs), nu, nk))
		}
		total = lo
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
	kern, err := mod.Kernel("kpeel")
	if err != nil {
		fail(err)
	}
	mk := func(err error) {
		if err != nil {
			fail(err)
		}
	}
	const maxHits = 1 << 18
	bN, err := cuda.NewBuffer(ctx, make([]uint32, 1), true)
	mk(err)
	bHi, err := cuda.NewBuffer(ctx, make([]uint64, maxHits), false)
	mk(err)
	bHu, err := cuda.NewBuffer(ctx, make([]uint64, 3*maxHits), false)
	mk(err)
	bE, err := cuda.NewBuffer(ctx, E, true)
	mk(err)
	bCs, err := cuda.NewBuffer(ctx, append([]byte{}, cs...), true)
	mk(err)

	fmt.Fprintf(os.Stderr, "gpupeel: kits %v, words %v, last block = %d unknown + %q, tail %q, %.3g work items per m\n",
		names, func() (w []string) {
			for _, r := range kits[names[0]] {
				w = append(w, r.w)
			}
			return
		}(), nu, *last, *tail, float64(total))
	envInt := func(name string, def int) int { // unset or negative = def; not an integer = an error
		s := os.Getenv(name)
		if s == "" {
			return def
		}
		v, err := strconv.Atoi(s)
		if err != nil {
			fail(fmt.Sprintf("%s=%q is not an integer", name, s))
		}
		if v >= 0 {
			return v
		}
		return def
	}
	local := uint64(256)
	if s := os.Getenv("GPUPEEL_BLOCK"); s != "" {
		v, err := strconv.Atoi(s)
		if err != nil || v < 1 || v > 1024 {
			fail(fmt.Sprintf("GPUPEEL_BLOCK=%q: threads per block must be 1..1024", s))
		}
		local = uint64(v)
	}
	// Two passes. Nearly every work item's search ends within a few steps, but GPU threads run in groups of 32 that
	// wait for their slowest member, so one item that searches for all of -iters steps holds 31 finished ones up.
	// Pass 1 gives every item only quickIters steps; the few that are still searching then are collected and run
	// again from the start, together, with the full -iters (pass 2). The result is the same as one full pass.
	quickIters := uint32(envInt("GPUPEEL_QUICK", 2048))
	bItems, err := cuda.NewBuffer(ctx, make([]uint64, maxHits), false)
	mk(err)
	found := 0
	nLaunch := 0
	for _, ms := range strings.Split(*mList, ",") {
		m, err := strconv.Atoi(strings.TrimSpace(ms))
		if err != nil || m < 1 || m > 3 {
			fail("bad -m")
		}
		t0 := time.Now()
		sols, given := 0, 0
		nuArg := uint32(nu)
		if noLast {
			nuArg = 255
		}
		// one launch over items lo..hi (of the list in bItems when list is set); returns the number of hit records
		launch := func(lo, hi uint64, iters uint32, list bool) int {
			bN.Items[0] = 0
			mk(bN.Write())
			lf := uint32(0)
			if list {
				lf = 1
			}
			// argument sizes follow kpeel's parameters: uint32 for uint, uint64 for ulong
			mk(kern.Launch(hi-lo, local, 0, bE, uint32(nk), uint32(nl), nuArg, known, bCs, uint32(len(cs)),
				uint32(m), iters, bN, bHi, bHu, uint32(maxHits), lo, hi, bItems, lf))
			mk(bN.Read()) // waits for the kernel
			nLaunch++
			return int(bN.Items[0])
		}
		// a solution record: the m shared blocks of item `it` are unmixk(us[..])
		solution := func(it uint64, us []uint64) {
			sols++
			// middle text, in name order: the last undone block is the earliest
			var mid []byte
			good := true
			for j := m - 1; j >= 0; j-- {
				k := unmixk(us[j])
				for x := 0; x < 8; x++ {
					b := byte(k >> (8 * x))
					mid = append(mid, b)
					if !inCs[b] {
						good = false
					}
				}
			}
			if !good {
				return
			}
			q := it
			lasts := make([]string, nk)
			for k := nk - 1; k >= 0 && !noLast; k-- {
				b := make([]byte, nu)
				for j := nu - 1; j >= 0; j-- {
					b[j] = cs[q%uint64(len(cs))]
					q /= uint64(len(cs))
				}
				lasts[k] = string(b) + *last
			}
			found++
			fmt.Printf("PASS m=%d  shared middle text %q  last blocks:", m, string(mid))
			for k, n := range names {
				fmt.Printf(" %s=%q", n, lasts[k])
			}
			fmt.Println()
		}
		const flag = uint64(1) << 63 // set in a record of an item that ran out of steps
		// every record of a full-length launch counts
		final := func(nh int) {
			mk(bHi.ReadN(0, nh))
			mk(bHu.ReadN(0, 3*nh))
			for i := 0; i < nh; i++ {
				if it := bHi.Items[i]; it&flag != 0 {
					given++
				} else {
					solution(it, bHu.Items[3*i:3*i+3])
				}
			}
		}
		quick := quickIters > 0 && quickIters < uint32(*iters)
		chunk := uint64(1 << 20)
		for base := uint64(0); base < total; {
			n := chunk
			if base+n > total {
				n = total - base
			}
			ts := time.Now()
			it1 := uint32(*iters)
			if quick {
				it1 = quickIters
			}
			nh := launch(base, base+n, it1, false)
			if nh > maxHits {
				if chunk > 1<<10 {
					chunk /= 4
					continue
				}
				if quick { // most items need a long search: one full pass from here on
					quick = false
					continue
				}
				if n > 1 { // still more records than the buffer holds: smaller launches, nothing is lost
					chunk = max(n/4, 1)
					continue
				}
				fmt.Fprintf(os.Stderr, "gpupeel: warning: %d records from one work item, %d kept\n", nh, maxHits)
				nh = maxHits
			}
			if !quick {
				final(nh)
			} else if nh > 0 {
				// pass 1: the items that ran out of quickIters steps go to pass 2; their solutions so far are dropped
				// (pass 2 finds them again), the solutions of finished items count
				mk(bHi.ReadN(0, nh))
				mk(bHu.ReadN(0, 3*nh))
				again := map[uint64]bool{}
				var list []uint64
				for i := 0; i < nh; i++ {
					if it := bHi.Items[i]; it&flag != 0 {
						again[it&^flag] = true
						list = append(list, it&^flag)
					}
				}
				type rec struct {
					it uint64
					u  [3]uint64
				}
				var keep []rec
				for i := 0; i < nh; i++ {
					if it := bHi.Items[i]; it&flag == 0 && !again[it] {
						keep = append(keep, rec{it, [3]uint64{bHu.Items[3*i], bHu.Items[3*i+1], bHu.Items[3*i+2]}})
					}
				}
				for _, r := range keep {
					solution(r.it, r.u[:])
				}
				// pass 2, in pieces small enough for the hit buffer
				copy(bItems.Items, list)
				mk(bItems.WriteN(0, len(list)))
				piece := uint64(len(list))
				for lo := uint64(0); lo < uint64(len(list)); {
					hi := min(lo+piece, uint64(len(list)))
					nh2 := launch(lo, hi, uint32(*iters), true)
					if nh2 > maxHits {
						if hi-lo > 1 {
							piece = (hi - lo + 1) / 2
							continue
						}
						fmt.Fprintf(os.Stderr, "gpupeel: warning: %d records from one work item, %d kept\n", nh2, maxHits)
						nh2 = maxHits
					}
					final(nh2)
					lo = hi
				}
				if uint64(len(list)) > n/2 { // most items need a long search: one full pass from here on
					quick = false
				}
			}
			dt := time.Since(ts)
			base += n
			if dt < 200*time.Millisecond && chunk < 1<<24 && nh < maxHits/4 {
				chunk *= 2
			} else if dt > 1500*time.Millisecond && chunk > 1<<12 {
				chunk /= 2
			}
		}
		fmt.Fprintf(os.Stderr, "m=%d: %.3g items, %d bit-level solutions, %d given up, %s\n", m, float64(total), sols, given,
			time.Since(t0).Round(time.Millisecond))
	}
	if stats {
		fmt.Fprintf(os.Stderr, "gpupeel: stats %d launches\n", nLaunch)
	}
	fmt.Fprintf(os.Stderr, "gpupeel: done, %d pass\n", found)
}
