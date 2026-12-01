// gpulen - GPU "length differential" solve for names with one or two unknown gaps (MurmurHash64A, seed 0).
//
//	gpulen [-prefix P] [-mid M] [-suffix T] -a LO-HI [-c LO-HI] [-p R] [-charset S] [-iters N] [-maxitems N]
//	       [-maxsolve N] [-dfs] [-part i/n] <obs.tsv> <out.tsv>
//	gpulen -batch [options] <jobs.tsv> <out.tsv>     (jobs.tsv: prefix<TAB>suffix<TAB>a range<TAB>hash:ending,...;
//	                                                  -mid and -c apply to every job)
//
// name_j = P + F + M + X + T + ending_j        (obs.tsv: hash<TAB>ending_j, endings of several different lengths)
//
// F (a characters) and X (c characters) are unknown and the same for every row; everything else is known.
// MurmurHash64A uses the name length only in its start state and every block step is h = (h ^ f(block)) * m,
// a T-function (bit k of the result depends only on bits 0..k). For each row the host runs the hash forward
// through the known blocks of P and backward from the hash through the known text after X. The blocks in
// between are then
//
//	constant  - no unknown byte (the middle of M)
//	solved    - found bit by bit from bit 0 up, pruned by every name length (at most 3, and at most as many
//	            as there are distinct lengths)
//	enumerated - the blocks with the fewest unknown bytes, when more than 3 blocks hold unknown bytes; every
//	            value of those bytes is one GPU work item
//
// Each work item is a search over the bits of the solved blocks, from bit 0 up. A solution is reported when the
// solved blocks decode to name characters; the host then checks every known byte and re-hashes every row. A name is
// printed (HIT line) and written to out.tsv (murmur64<TAB>hash<TAB>name per matching row) only when rows of at least
// two different lengths, and of every length used, match. Rows of one length that disagree are tried one choice at a
// time (up to 64 combinations). A case is skipped with a message when the rows' endings differ inside the last
// unknown block (give a -suffix that covers that block, i.e. at least 7 characters, to avoid this), when its unknown
// blocks span more than 16 blocks, or when it would enumerate more than 12 bytes or more than -maxitems work items.
//
// Two search orders. Breadth-first (the default when a case has at most 4 lengths and 8 blocks between the first and
// last solved block): the work items go in batches of 2^20; kinit writes each item's constants and root node, then
// one kstep launch per bit position turns the list of live nodes into the list of their live children. Depth-first
// (-dfs, and every other case): one GPU thread runs the whole search of one item (klen); items that run past -iters
// search steps are retried with 32x the budget, four times. A breadth-first batch whose live nodes overflow the lists
// is halved; at 4096 items or fewer it runs depth-first instead. A batch or launch with more solutions than the hit
// buffer holds is run again in smaller pieces, down to one item, so no solution is dropped short of one item with
// over 4M of them (then a warning says how many were kept).
//
// Rows (or job lines) that cannot be read are skipped with a warning that counts them. -a and -c ranges must be
// 0 <= LO <= HI; -maxsolve 1..3, -iters >= 1, -p -1..7 and a non-empty -charset are checked.
//
// Cost = charset^(enumerated bytes) work items; wrong items die within a few bits. Cases that take over 0.2 s print
// a "time:" line (GPU time per search order, launches, host time), and the last line gives the CPU time used.
//
// Environment:
//
//	CUDA_SCHED=auto|spin|yield|block   how the host thread waits for the GPU (tools/cuda; default auto)
//
// From Git Bash, a -prefix/-mid/-suffix value that starts with "/" is rewritten into a Windows path by MSYS before
// the tool sees it; set MSYS_NO_PATHCONV=1 for such runs. The tool does not detect this.
//
// Build: CGO_ENABLED=0 go build -o gpulen.exe .  (no C compiler; the kernels are in kernel.cu, compiled to kernel.ptx
// by tools/cuda/mkptx.py and embedded). Runs on NVIDIA GPUs through the CUDA driver.
package main

import (
	"bufio"
	_ "embed"
	"flag"
	"fmt"
	"os"
	"sort"
	"strconv"
	"strings"
	"syscall"
	"time"

	"stingray/cuda"
)

const (
	mConst = 0xc6a4a7935bd1e995
	mInv   = 0x5f7a0ea7e59b19bd
	rConst = 47
	maxB   = 16
)

func mixk(k uint64) uint64   { k *= mConst; k ^= k >> rConst; k *= mConst; return k }
func unmixk(k uint64) uint64 { k *= mInv; k ^= k >> rConst; k *= mInv; return k }
func unxs(x uint64) uint64   { return x ^ (x >> rConst) }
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
	h = unxs(h)
	h *= mConst
	return unxs(h)
}

// state before the known text `rest` (which starts on a block boundary)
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

func fail(err any) { fmt.Fprintln(os.Stderr, "gpulen:", err); os.Exit(1) }

func rng(s string) (int, int) {
	p := strings.SplitN(s, "-", 2)
	lo, err := strconv.Atoi(p[0])
	if err != nil {
		fail("bad range " + s)
	}
	hi := lo
	if len(p) == 2 {
		if hi, err = strconv.Atoi(p[1]); err != nil {
			fail("bad range " + s)
		}
	}
	if lo < 0 || hi < lo {
		fail("bad range " + s + " (want LO-HI with 0 <= LO <= HI)")
	}
	return lo, hi
}

//go:embed kernel.ptx
var kernelPTX []byte

type row struct {
	h   uint64
	end []byte
}

func main() {
	prefix := flag.String("prefix", "", "known beginning P")
	mid := flag.String("mid", "", "known text M between the two gaps (with -batch: the same for every job)")
	suffix := flag.String("suffix", "", "known text T after the second gap (before each row's ending)")
	aR := flag.String("a", "", "length range of the first gap F, e.g. 12-19")
	cR := flag.String("c", "0", "length range of the second gap X (with -batch: the same for every job)")
	pRes := flag.Int("p", -1, "only cases with (len(P)+a+len(M)+c+len(T)) % 8 == p")
	charset := flag.String("charset", "abcdefghijklmnopqrstuvwxyz0123456789_", "characters of F and X")
	iters := flag.Uint("iters", 16384, "node evaluations per work item in the first pass; items that run out are retried with 32x the budget, four times")
	maxItems := flag.Float64("maxitems", 3e9, "skip cases with more work items than this")
	maxSolve := flag.Int("maxsolve", 3, "solved blocks (1-3)")
	dfs := flag.Bool("dfs", false, "use the depth-first kernel (the breadth-first one is used when a case has at most 4 lengths and 8 blocks between the first and last solved block)")
	part := flag.String("part", "0/1", "run only slice i of n of each case's work items, e.g. 2/8 (slices 0..n-1), to fit a time limit")
	batch := flag.Bool("batch", false, "<obs.tsv> is a job list (prefix, suffix, a range, hash:ending,... per line): many solves, one start-up")
	flag.Parse()
	args := flag.Args()
	var partI, partN uint64 = 0, 1
	if _, err := fmt.Sscanf(*part, "%d/%d", &partI, &partN); err != nil || partN == 0 || partI >= partN {
		fail(fmt.Errorf("bad -part %q", *part))
	}
	if len(args) != 2 || (*aR == "" && !*batch) {
		fmt.Fprintln(os.Stderr, "usage: gpulen [-prefix P] [-mid M] [-suffix T] -a LO-HI [-c LO-HI] [-p R] [-charset S] [-iters N]\n"+
			"              [-maxitems N] [-maxsolve N] [-dfs] [-part i/n] <obs.tsv> <out.tsv>\n"+
			"       gpulen -batch [-mid M] [-c LO-HI] [-p R] [-charset S] [-iters N] [-maxitems N] [-maxsolve N] [-dfs]\n"+
			"              [-part i/n] <jobs.tsv> <out.tsv>     (jobs.tsv: prefix<TAB>suffix<TAB>a range<TAB>hash:ending,...;\n"+
			"              -mid and -c apply to every job)")
		os.Exit(2)
	}
	if *maxSolve < 1 {
		fail("-maxsolve must be 1 to 3")
	}
	if *iters < 1 {
		fail("-iters must be at least 1")
	}
	if *pRes < -1 || *pRes > 7 {
		fail("-p must be 0 to 7")
	}
	if *charset == "" {
		fail("empty -charset")
	}
	Mi := []byte(*mid)
	// one job = one prefix / suffix / row set / gap range. Without -batch there is one job, from the flags and
	// <obs.tsv>. With -batch, <obs.tsv> is a job list: prefix<TAB>suffix<TAB>a range<TAB>hash:ending,hash:ending,...
	// (one GPU start-up for all jobs; a "JOB n" line goes to stderr and stdout before each).
	type job struct {
		P, T []byte
		rows []row
		a    string
	}
	var jobs []job
	f, err := os.Open(args[0])
	if err != nil {
		fail(err)
	}
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 1<<26)
	badRows, badLines := 0, 0 // rows / job lines that could not be read (skipped, counted in a warning)
	if *batch {
		for sc.Scan() {
			p := strings.Split(strings.TrimRight(sc.Text(), "\r\n"), "\t")
			if strings.HasPrefix(p[0], "#") || (len(p) == 1 && p[0] == "") {
				continue
			}
			if len(p) < 4 {
				badLines++
				continue
			}
			jb := job{P: []byte(p[0]), T: []byte(p[1]), a: p[2]}
			for _, kv := range strings.Split(p[3], ",") {
				he := strings.SplitN(kv, ":", 2)
				if len(he) != 2 {
					if kv != "" {
						badRows++
					}
					continue
				}
				h, err := strconv.ParseUint(he[0], 16, 64)
				if err != nil {
					badRows++
					continue
				}
				jb.rows = append(jb.rows, row{h, append(append([]byte{}, jb.T...), he[1]...)})
			}
			if len(jb.rows) > 0 {
				jobs = append(jobs, jb)
			}
		}
	} else {
		jb := job{P: []byte(*prefix), T: []byte(*suffix), a: *aR}
		for sc.Scan() {
			p := strings.Split(strings.TrimRight(sc.Text(), "\r\n"), "\t")
			if strings.HasPrefix(p[0], "#") || (len(p) == 1 && p[0] == "") {
				continue
			}
			if len(p) < 2 {
				badRows++
				continue
			}
			h, err := strconv.ParseUint(p[0], 16, 64)
			if err != nil {
				badRows++
				continue
			}
			jb.rows = append(jb.rows, row{h, append(append([]byte{}, jb.T...), p[1]...)})
		}
		if len(jb.rows) > 0 {
			jobs = append(jobs, jb)
		}
	}
	if err := sc.Err(); err != nil {
		fail(fmt.Errorf("%s: %w", args[0], err))
	}
	f.Close()
	if badLines > 0 {
		fmt.Fprintf(os.Stderr, "gpulen: warning: %d job lines with fewer than 4 fields skipped\n", badLines)
	}
	if badRows > 0 {
		fmt.Fprintf(os.Stderr, "gpulen: warning: %d rows without a hex hash and an ending skipped\n", badRows)
	}
	if len(jobs) == 0 {
		fail("no rows in " + args[0])
	}
	cs := []byte(*charset)
	csm := make([]uint32, 8)
	for _, c := range cs {
		csm[c>>5] |= 1 << (c & 31)
	}
	for _, c := range Mi { // known bytes may share a solved block
		csm[c>>5] |= 1 << (c & 31)
	}
	for _, jb := range jobs {
		for _, s := range [][]byte{jb.P, jb.T} {
			for _, c := range s {
				csm[c>>5] |= 1 << (c & 31)
			}
		}
	}
	inCs := map[byte]bool{}
	for _, c := range cs {
		inCs[c] = true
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
	kern, err := mod.Kernel("klen")
	if err != nil {
		fail(err)
	}
	mk := func(err error) {
		if err != nil {
			fail(err)
		}
	}
	const maxHits = 1 << 22
	const listCap = 1 << 22
	bN, err := cuda.NewBuffer(ctx, make([]uint32, 1), true)
	mk(err)
	bHi, err := cuda.NewBuffer(ctx, make([]uint64, maxHits), true)
	mk(err)
	bHu, err := cuda.NewBuffer(ctx, make([]uint64, 3*maxHits), true)
	mk(err)
	bList, err := cuda.NewBuffer(ctx, make([]uint64, listCap), true)
	mk(err)
	bCs, err := cuda.NewBuffer(ctx, append([]byte{}, cs...), true)
	mk(err)
	bCsm, err := cuda.NewBuffer(ctx, csm, true)
	mk(err)
	bType, err := cuda.NewBuffer(ctx, make([]byte, maxB), true)
	mk(err)
	bVal, err := cuda.NewBuffer(ctx, make([]uint64, maxB), true)
	mk(err)
	bSidx, err := cuda.NewBuffer(ctx, make([]byte, maxB), true)
	mk(err)
	bEblk, err := cuda.NewBuffer(ctx, make([]byte, 64), true)
	mk(err)
	bEsh, err := cuda.NewBuffer(ctx, make([]byte, 64), true)
	mk(err)
	bS0, err := cuda.NewBuffer(ctx, make([]uint64, 8), true)
	mk(err)
	bEnd, err := cuda.NewBuffer(ctx, make([]uint64, 8), true)
	mk(err)
	// breadth-first kernels: per-item constants, two node lists (in/out), a second counter for hits
	const bfsB = 1 << 20   // work items per batch
	const bfsCap = 1 << 25 // live search nodes per list
	kInit, err := mod.Kernel("kinit")
	mk(err)
	kStep, err := mod.Kernel("kstep")
	mk(err)
	bSS, err := cuda.NewBuffer(ctx, make([]byte, 8), true)
	mk(err)
	// bCnt[k] = live nodes entering bit k (k = 0..64), bCnt[65] = solutions found (NHIT in kernel.cu)
	bCnt, err := cuda.NewBuffer(ctx, make([]uint32, 66), true)
	mk(err)
	// device-only memory (no host copy): the per-item constants and the two node lists
	var mCtx *cuda.Buffer[uint64]
	var mFi [2]*cuda.Buffer[uint32]
	var mFu [2]*cuda.Buffer[uint64]
	bfsReady := false
	bfsAlloc := func() {
		if bfsReady {
			return
		}
		bfsReady = true
		var e error
		mCtx, e = cuda.Alloc[uint64](ctx, bfsB*16)
		mk(e)
		for i := 0; i < 2; i++ {
			mFi[i], e = cuda.Alloc[uint32](ctx, bfsCap)
			mk(e)
			mFu[i], e = cuda.Alloc[uint64](ctx, bfsCap*3)
			mk(e)
		}
	}

	out, err := os.OpenFile(args[1], os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	if err != nil {
		fail(err)
	}
	defer out.Close()

	clo, chi := rng(*cR)
	found := 0
	const local = 256 // threads per block, all three kernels (kstep's shared array is this size; 128-256 measured best)
	for ji, jb := range jobs {
		P, T, rows := jb.P, jb.T, jb.rows
		alo, ahi := rng(jb.a)
		seen := map[string]bool{}
		if *batch {
			fmt.Fprintf(os.Stderr, "JOB %d\n", ji)
			fmt.Printf("JOB %d\n", ji)
		}
		for a := alo; a <= ahi; a++ {
			for c := clo; c <= chi; c++ {
				end := len(P) + a + len(Mi) + c
				if *pRes >= 0 && (end+len(T))%8 != *pRes {
					continue
				}
				if a+c == 0 {
					continue
				}
				// layout of the name up to the end of X; unk marks unknown bytes
				lay := make([]byte, 0, end+8)
				unk := make([]bool, 0, end+8)
				add := func(b []byte, u bool) {
					for _, x := range b {
						lay = append(lay, x)
						unk = append(unk, u)
					}
				}
				add(P, false)
				add(make([]byte, a), true)
				add(Mi, false)
				add(make([]byte, c), true)
				first := len(P)
				if a == 0 {
					first = len(P) + len(Mi)
				}
				b0 := first / 8
				b1 := (end - 1) / 8
				cut := 8 * (b1 + 1)
				off := cut - end
				okCase := true
				for _, r := range rows {
					if len(r.end) < off || string(r.end[:off]) != string(rows[0].end[:off]) {
						okCase = false
					}
				}
				if !okCase {
					fmt.Fprintf(os.Stderr, "a=%d c=%d: skipped (the endings differ inside the last unknown block)\n", a, c)
					continue
				}
				add(rows[0].end[:off], false)
				nb := b1 - b0 + 1
				if nb > maxB {
					fmt.Fprintf(os.Stderr, "a=%d c=%d: skipped (%d blocks, more than %d)\n", a, c, nb, maxB)
					continue
				}
				// observations: one per distinct name length
				type ob struct{ s0, e uint64 }
				opts := map[int][]ob{} // per name length: the distinct observations (rows of one length may disagree)
				for _, r := range rows {
					L := end + len(r.end)
					s := uint64(L) * mConst
					for i := 0; i < b0; i++ {
						s = (s ^ mixk(le64(lay[8*i:8*i+8]))) * mConst
					}
					o := ob{s, back(r.h, r.end[off:])}
					dup := false
					for _, p := range opts[L] {
						if p == o {
							dup = true
						}
					}
					if !dup {
						opts[L] = append(opts[L], o)
					}
				}
				var Ls []int
				for L := range opts {
					Ls = append(Ls, L)
				}
				sort.Ints(Ls)
				if len(Ls) > 8 {
					Ls = Ls[:8]
				}
				nj := len(Ls)
				// classify blocks
				type bi struct{ idx, nu int }
				var ub []bi
				btype := make([]byte, maxB)
				bval := make([]uint64, maxB)
				sidx := make([]byte, maxB)
				for b := 0; b < nb; b++ {
					nu := 0
					for i := 0; i < 8; i++ {
						if unk[8*(b0+b)+i] {
							nu++
						}
					}
					if nu == 0 {
						bval[b] = mixk(le64(lay[8*(b0+b) : 8*(b0+b)+8]))
					} else {
						ub = append(ub, bi{b, nu})
					}
				}
				ns := *maxSolve
				if ns > 3 {
					ns = 3
				}
				if ns > nj {
					ns = nj
				}
				if ns > len(ub) {
					ns = len(ub)
				}
				sort.SliceStable(ub, func(i, j int) bool { return ub[i].nu > ub[j].nu })
				solve := ub[:ns]
				enum := ub[ns:]
				sort.Slice(solve, func(i, j int) bool { return solve[i].idx < solve[j].idx })
				sort.Slice(enum, func(i, j int) bool { return enum[i].idx < enum[j].idx })
				for i, s := range solve {
					btype[s.idx] = 2
					sidx[s.idx] = byte(i)
				}
				eblk := make([]byte, 64)
				esh := make([]byte, 64)
				ne := 0
				items := 1.0
				for _, e := range enum {
					btype[e.idx] = 1
					var known uint64
					for i := 0; i < 8; i++ {
						pos := 8*(b0+e.idx) + i
						if unk[pos] {
							if ne < len(eblk) { // past 12 the case is skipped below; this keeps the count going without overflowing
								eblk[ne] = byte(e.idx)
								esh[ne] = byte(8 * i)
							}
							ne++
							items *= float64(len(cs))
						} else {
							known |= uint64(lay[pos]) << (8 * i)
						}
					}
					bval[e.idx] = known
				}
				if ne > 12 {
					fmt.Fprintf(os.Stderr, "a=%d c=%d: skipped (%d enumerated bytes, more than 12)\n", a, c, ne)
					continue
				}
				if items > *maxItems {
					fmt.Fprintf(os.Stderr, "a=%d c=%d: skipped (%d enumerated bytes = %.2g work items, over -maxitems)\n", a, c, ne, items)
					continue
				}
				total := uint64(items)
				copy(bType.Items, btype)
				copy(bVal.Items, bval)
				copy(bSidx.Items, sidx)
				copy(bEblk.Items, eblk)
				copy(bEsh.Items, esh)
				// rows of one length that disagree (a mislabeled part, a LUT that lives elsewhere): try each choice
				ncombo := 1
				for _, L := range Ls {
					ncombo *= len(opts[L])
				}
				if ncombo > 64 {
					ncombo = 64
				}
				mk(bType.Write())
				mk(bVal.Write())
				mk(bSidx.Write())
				mk(bEblk.Write())
				mk(bEsh.Write())
				t0 := time.Now()
				var tStep, tDfs time.Duration // GPU time (launch to result): kinit + kstep, klen
				nLaunch := 0
				raw := 0
				var deferred []uint64
				report := func(item uint64, u [3]uint64) {
					raw++
					blocks := make([][]byte, nb)
					for b := 0; b < nb; b++ {
						blocks[b] = append([]byte{}, lay[8*(b0+b):8*(b0+b)+8]...)
					}
					q := item
					for e := ne - 1; e >= 0; e-- {
						d := q % uint64(len(cs))
						q /= uint64(len(cs))
						blocks[eblk[e]][esh[e]/8] = cs[d]
					}
					for i, s := range solve {
						k := unmixk(u[i])
						for x := 0; x < 8; x++ {
							blocks[s.idx][x] = byte(k >> (8 * x))
						}
					}
					name := append([]byte{}, lay[:8*b0]...)
					for b := 0; b < nb; b++ {
						name = append(name, blocks[b]...)
					}
					for i := 8 * b0; i < len(name); i++ {
						if unk[i] {
							if !inCs[name[i]] {
								return
							}
						} else if name[i] != lay[i] {
							return
						}
					}
					stem := name[:end]
					okRows := 0
					okLens := map[int]bool{}
					for _, r := range rows {
						if murmur64(append(append([]byte{}, stem...), r.end...)) == r.h {
							okRows++
							okLens[len(r.end)] = true
						}
					}
					if len(okLens) < nj || len(okLens) < 2 {
						return
					}
					if seen[string(stem)] {
						return
					}
					seen[string(stem)] = true
					found++
					fmt.Printf("HIT a=%d c=%d  %s   (%d of %d rows match)\n", a, c, string(stem)+string(T), okRows, len(rows))
					for _, r := range rows {
						if murmur64(append(append([]byte{}, stem...), r.end...)) == r.h {
							fmt.Fprintf(out, "murmur64\t%016x\t%s\n", r.h, string(stem)+string(r.end))
						}
					}
				}
				spanFirst, spanLast := -1, -1
				for b := 0; b < nb; b++ {
					if btype[b] == 2 {
						if spanFirst < 0 {
							spanFirst = b
						}
						spanLast = b
					}
				}
				spanN := spanLast - spanFirst + 1
				useBFS := !*dfs && nj <= 4 && spanN <= 8
				peak := 0.0
				var bfs func(base, n uint64, forecast bool)
				var run func(tot uint64, useList uint32, it uint32)
				runStart := uint64(0)
				nFallback := uint64(0) // items of batches too dense for the breadth-first lists, run depth-first instead
				var prof [64]uint32    // live nodes entering each bit position in the last batch of profN items
				var profN uint64
				nRedo := 0
				bfsStep := uint64(bfsB) // work items per batch: halved when a batch has more live nodes than a list holds
				if useBFS {
					bfsAlloc()
					for i := 0; i < 8; i++ {
						bSS.Items[i] = 255
						if i < spanN && btype[spanFirst+i] == 2 {
							bSS.Items[i] = sidx[spanFirst+i]
						}
					}
					mk(bSS.Write())
				}
				// One batch of work items. The launch for bit k must be at least as wide as the list of live nodes that enters
				// bit k (bCnt[k], counted on the GPU). Reading that count after every launch costs a round trip to the GPU per
				// bit: over 60 per batch, and with strong pruning most of them are for a handful of nodes. Batches of one case
				// look alike, so the counts of the batch before are the forecast for this one: every bit position is launched
				// at once with the forecast width plus a margin, and the counts are read once at the end. A list that turned
				// out longer than its launch (or no forecast yet) means the batch is done again one launch per read.
				bfs = func(base, n uint64, forecast bool) {
					cnt := bCnt.Items
					for i := range cnt {
						cnt[i] = 0
					}
					mk(bCnt.Write())
					tk := time.Now()
					// argument sizes must match the kernel parameters (uint32 = uint, uint64 = ulong)
					mk(kInit.Launch(n, local, 0, bType, bVal, bSidx, uint32(nb), bEblk, bEsh, uint32(ne),
						bCs, uint32(len(cs)), bS0, bEnd, uint32(nj), base, uint32(n), mCtx, mFi[0], mFu[0], bCnt))
					nLaunch++
					step := func(k int, threads uint64) { // bit k: list k%2 -> list 1-k%2
						mk(kStep.Launch(threads, local, 0, uint32(k), mCtx, bSS, uint32(spanN), uint32(nj), uint32(ns),
							mFi[k&1], mFu[k&1], mFi[1-k&1], mFu[1-k&1], bCnt, uint32(bfsCap),
							bCsm, bHi, bHu, uint32(maxHits)))
						nLaunch++
					}
					k := 0 // the next bit position to launch
					if forecast && profN > 0 {
						var width [64]uint64
						for ; k < 64; k++ {
							if k > 0 && prof[k] == 0 && prof[k-1] == 0 {
								break // the lists were empty from here on last time: checked below, continued if not
							}
							w := uint64(float64(prof[k])/float64(profN)*float64(n)*1.25) + 16384
							if w > bfsCap {
								w = bfsCap
							}
							width[k] = w
							step(k, w)
						}
						mk(bCnt.Read()) // waits for all of them
						for i := 0; i < k; i++ {
							if uint64(cnt[i]) > width[i] && width[i] < bfsCap { // a list longer than its launch: part of it was not looked at
								tStep += time.Since(tk)
								nRedo++
								bfs(base, n, false)
								return
							}
						}
					} else {
						mk(bCnt.Read())
					}
					for ; k < 64 && cnt[k] > 0 && cnt[k] <= bfsCap; k++ {
						step(k, uint64(cnt[k]))
						mk(bCnt.Read())
					}
					tStep += time.Since(tk)
					for i := 0; i < 65; i++ {
						if cnt[i] > bfsCap { // more live nodes than the list holds: do this batch in two halves
							if n <= 4096 {
								// still too many for a small batch: the depth-first kernel takes these items, one thread
								// each and no list (items that run out of steps join the deferred retries below)
								saved := runStart
								runStart = base
								run(base+n, 0, uint32(*iters))
								runStart = saved
								nFallback += n
								return
							}
							h := n / 2
							if h < bfsStep {
								bfsStep = h // the batches after this one start at a size that fits
							}
							bfs(base, h, forecast)
							bfs(base+h, n-h, forecast)
							return
						}
					}
					copy(prof[:], cnt[:64])
					profN = n
					for i := 0; i < 64; i++ {
						if r := float64(cnt[i]) / float64(n); r > peak {
							peak = r
						}
					}
					nh := int(cnt[65])
					if nh > maxHits {
						if n > 1 { // more solutions than the hit buffer holds: this batch again in two halves, nothing lost
							h := n / 2
							bfs(base, h, forecast)
							bfs(base+h, n-h, forecast)
							return
						}
						fmt.Fprintf(os.Stderr, "gpulen: warning: %d candidates from one work item, %d kept\n", nh, maxHits)
						nh = maxHits
					}
					if nh > 0 {
						mk(bHi.ReadN(0, nh))
						mk(bHu.ReadN(0, 3*nh))
						for i := 0; i < nh; i++ {
							report(base+bHi.Items[i], [3]uint64{bHu.Items[3*i], bHu.Items[3*i+1], bHu.Items[3*i+2]})
						}
					}
				}
				run = func(tot uint64, useList uint32, it uint32) {
					chunk := uint64(1 << 18)
					for base := runStart; base < tot; {
						n := chunk
						if base+n > tot {
							n = tot - base
						}
						bN.Items[0] = 0
						mk(bN.Write())
						ts := time.Now()
						mk(kern.Launch(n, local, 0, bType, bVal, bSidx, uint32(nb), bEblk, bEsh, uint32(ne),
							bCs, uint32(len(cs)), bS0, bEnd, uint32(nj), uint32(ns), bCsm, it, bList, useList,
							bN, bHi, bHu, uint32(maxHits), base, base+n))
						mk(ctx.Sync())
						dt := time.Since(ts)
						tDfs += dt
						nLaunch++
						mk(bN.Read())
						nh := int(bN.Items[0])
						if nh > maxHits { // too many reports for the buffer: redo this range in smaller launches
							if n > 1 {
								chunk = max(n/4, 1)
								continue
							}
							fmt.Fprintf(os.Stderr, "gpulen: warning: %d reports in one launch of %d items, %d kept\n", nh, n, maxHits)
							nh = maxHits
						}
						if nh > 0 {
							mk(bHi.ReadN(0, nh))
							mk(bHu.ReadN(0, 3*nh))
							for i := 0; i < nh; i++ {
								hi := bHi.Items[i]
								if hi>>63 != 0 {
									deferred = append(deferred, hi&^(1<<63))
									continue
								}
								report(hi, [3]uint64{bHu.Items[3*i], bHu.Items[3*i+1], bHu.Items[3*i+2]})
							}
						}
						base += n
						if dt < 300*time.Millisecond && chunk < 1<<24 && nh < maxHits/4 {
							chunk *= 2
						} else if dt > 1500*time.Millisecond && chunk > 1<<10 {
							chunk /= 2
						}
					}
				}
				nd := 0
				lost := 0
				for combo := 0; combo < ncombo; combo++ {
					q := combo
					for j, L := range Ls {
						o := opts[L][q%len(opts[L])]
						q /= len(opts[L])
						bS0.Items[j] = o.s0
						bEnd.Items[j] = o.e
					}
					mk(bS0.Write())
					mk(bEnd.Write())
					deferred = nil
					runStart = total / partN * partI
					partEnd := total
					if partI+1 < partN {
						partEnd = total / partN * (partI + 1)
					}
					if useBFS {
						for b := runStart; b < partEnd; {
							n := bfsStep
							if b+n > partEnd {
								n = partEnd - b
							}
							bfs(b, n, true)
							b += n
						}
					} else {
						run(partEnd, 0, uint32(*iters))
					}
					runStart = 0
					nd += len(deferred)
					// retry the items that ran out of steps, as a dense list, with a 32x larger budget each pass
					it := uint64(*iters)
					for pass := 0; pass < 4 && len(deferred) > 0; pass++ {
						it *= 32
						if it > 1<<31 {
							it = 1 << 31
						}
						d := deferred
						deferred = nil
						for i := 0; i < len(d); i += listCap {
							j := i + listCap
							if j > len(d) {
								j = len(d)
							}
							copy(bList.Items, d[i:j])
							mk(bList.WriteN(0, j-i))
							run(uint64(j-i), 1, uint32(it))
						}
					}
					lost += len(deferred)
				}
				fmt.Fprintf(os.Stderr, "a=%d c=%d: %d blocks (%d solved, %d enumerated bytes), %d lengths, %.3g items, %d raw, %d deferred, %d unfinished, %s%s\n",
					a, c, nb, ns, ne, nj, items, raw, nd, lost, time.Since(t0).Round(time.Millisecond),
					map[bool]string{true: fmt.Sprintf(" (breadth-first, peak %.1f live nodes per item)", peak), false: ""}[useBFS])
				if nFallback > 0 {
					fmt.Fprintf(os.Stderr, "  %d items had too many live search nodes for the breadth-first lists and ran depth-first\n", nFallback)
				}
				if el := time.Since(t0); el > 200*time.Millisecond { // where the time went, for cases worth looking at
					fmt.Fprintf(os.Stderr, "  time: breadth-first kernels %s, depth-first kernel %s on the GPU in %d launches (%d batches redone), host %s\n",
						tStep.Round(time.Millisecond), tDfs.Round(time.Millisecond), nLaunch, nRedo,
						(el - tStep - tDfs).Round(time.Millisecond))
				}
			}
		}
	}
	fmt.Fprintf(os.Stderr, "gpulen: done, %d hits (CPU time %s)\n", found, cpuTime().Round(10*time.Millisecond))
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
