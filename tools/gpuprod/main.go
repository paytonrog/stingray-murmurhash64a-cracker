// gpuprod: GPU (CUDA) product-mode MurmurHash64A name cracker: the candidates of `namehash product`, with its own
// arguments (no workers argument) and the longest part last instead of first.
//
//	gpuprod <targets.tsv> <out.tsv> <part1.txt> [part2.txt ...]
//	gpuprod -batch <targets.tsv> <out.tsv> <batch.txt>          (many products; see run.go)
//
// Every concatenation of one line from each part file (a line `<empty>` = empty string) is hashed with
// MurmurHash64A (seed 0) and checked against the target hashes (targets.tsv: `kind<TAB>64<TAB>hash` lines, or bare
// 16-hex lines; 32-bit lines are ignored). Hits are verified on the host and appended to out.tsv as
// `kind<TAB>hash<TAB>name`. Put the longest list LAST (the opposite of namehash). Blank lines in a part file are
// skipped; in a -batch file a blank line is the empty string, as in `namehash batch`.
//
// How it is fast:
//
//   - Each GPU thread takes one combination of parts 1..n-1 (the prefix) and loops over the last part. MurmurHash64A
//     mixes the total length in first (h0 = len*m), so the last part is grouped by length and the prefix is hashed
//     once per length group, 8 bytes at a time (strings packed into little-endian words).
//
//   - The last part is pre-mixed on the host for each of the 8 prefix alignments: every block that lies wholly inside
//     the entry is stored as mixk(block), so on the GPU it costs one multiply instead of three; only the block that
//     straddles the prefix/entry boundary is mixed on the GPU.
//
//   - Targets are stored as V = the state just before MurmurHash64A's last multiply (unxs(unxs(T)*m^-1)*m^-1), so the
//     final multiply and the finalizer are skipped: a candidate matches when (h ^ X_last) == V.
//
//   - Two-stage prefilter: a bitmap in shared memory (2^17 bits by default), then a 2^27-bit bitmap in global memory
//     (L2), then the open-addressing table.
//
//   - Prefix parts are sorted by length, so neighbouring threads share an alignment (less branch divergence).
//
//   - Launches adapt to ~0.15-0.6 s each (GPUPROD_LAUNCH_MS), so the display stays responsive and the Windows GPU
//     watchdog never fires.
//
//   - Blocks of 512 threads: the shared-memory bitmap is shared by more threads, so far more warps fit per SM
//     (64-thread blocks leave ~6 warps per SM; 512 is 2.4-3x faster on both long paths and short words).
//
//   - The last part is cut into slices of ~6000 entries and a thread is one (slice, prefix), slice-major: the
//     threads running at one time read the same slice, so it stays in the GPU's cache. A last part of millions of
//     lines runs about as fast as one of thousands (see the measurements at lsplit in run.go).
//
//   - Cheapest per candidate is a last part of short strings (a few thousand suffix words: ~350 GH/s on an RTX 4090);
//     long last-part entries cost one more multiply per 8 bytes. Batch mode therefore folds a short last part into
//     its neighbour only when that pays (foldPays in run.go).
//
// Limits: part lines over 255 bytes are skipped (with a warning); at most 13 parts on the command line (batch mode
// folds more). A name is written once per run even when several combinations of the parts give it.
//
// Integer environment variables that are set but not integers are an error.
//
// Environment (all optional; tuning switches, the defaults are the measured best):
//
//	GPUPROD_LOCAL      threads per block, 1..1024 (default 512; anything else is an error)
//	GPUPROD_LBITS      bits of the shared-memory bitmap, 5..18 (default 17 = 16 KB; 18 is the most that fits in a
//	                   block's 48 KB of shared memory)
//	GPUPROD_GBM        0 = no global bitmap (default: on)
//	GPUPROD_LSPLIT     slices of the last part (default: entries / 6000, at least 2^20 threads, at least 512 entries
//	                   per slice)
//	GPUPROD_LAUNCH_MS  a launch shorter than this doubles the next one, one over 4x this halves it (default 150)
//	GPUPROD_MAXHITS    hits kept per launch (default 65536; a launch with more is redone in smaller ones)
//	GPUPROD_STATS      1 = print a STATS line: where the time went (host preparation, uploads, launches, hits, CPU)
//	GPUPROD_REST       "S,P" = after every S seconds of GPU time, pause P seconds (default: no pauses)
//	GPUPROD_SHORTLAST  batch mode: a last part shorter than this may be folded into its neighbour (default 2000)
//	GPUPROD_FOLD       batch mode: always | never fold a short last part (default: only when foldPays says so)
//	GPUPROD_CPUMAX     batch mode: products up to this many candidates are hashed on the host (default 10000)
//	CUDA_SCHED         how the host waits for the GPU (tools/cuda); gpuprod sets block when it is unset
//
// Measured on an RTX 4090 (15k targets): blocks of 256 are 8-26% slower than 512, 1024 17-27% slower; LBITS 16 is
// 3-11% slower than 17 and 18 is 1-29% slower (with 17, more blocks fit per SM); no global bitmap is 16-23% slower
// (3% faster at 30 targets).
//
// Build: go build -o gpuprod.exe .   (pure Go; the kernel is kernel.cu, compiled to kernel.ptx by
// tools/cuda/mkptx.py and embedded). Runs on NVIDIA GPUs through the CUDA driver.
package main

import (
	"bufio"
	_ "embed"
	"fmt"
	"os"
	"strconv"
	"strings"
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

// le64 reads up to 8 bytes little-endian (zero padded).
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
		if len(l) > 255 {
			long++
			continue
		}
		out = append(out, l)
	}
	if err := sc.Err(); err != nil {
		fail(fmt.Errorf("%s: %w", path, err))
	}
	if long > 0 {
		fmt.Fprintf(os.Stderr, "gpuprod: warning: %s: %d lines over 255 bytes skipped\n", path, long)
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
		fail(fmt.Errorf("%s: %w", path, err))
	}
	return t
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

// envBlock: threads per block from the environment (def when unset); CUDA allows 1..1024.
func envBlock(name string, def int) uint64 {
	s := os.Getenv(name)
	if s == "" {
		return uint64(def)
	}
	v, err := strconv.Atoi(s)
	if err != nil || v < 1 || v > 1024 {
		fail(fmt.Sprintf("%s=%q: threads per block must be 1..1024", name, s))
	}
	return uint64(v)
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
	fmt.Fprintln(os.Stderr, "gpuprod:", err)
	os.Exit(1)
}

//go:embed kernel.ptx
var kernelPTX []byte
