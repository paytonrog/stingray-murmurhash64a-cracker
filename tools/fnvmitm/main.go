// fnvmitm: meet-in-the-middle cracker for Wwise ids (FNV-1 32 of the lowercased name, AK GetIDFromString) over
// products of word lists. CPU, multi-threaded.
//
//	fnvmitm [-split K] [-mem N] [-confirm forms] [-need N] [-nopair] [-maxraw N] <targets> <out.tsv> <part1> ... <partN>
//
// Candidates are every concatenation of one line from each part file (`<empty>` = empty string; lines are
// lowercased). Parts 1..K form the prefix side, K+1..N the suffix side (default K = N-1).
//
// FNV-1 32 is h = (h * 16777619) ^ byte from 2166136261, with no length term and no finalizer, and every byte step is
// invertible (the prime is odd). So prefixes are hashed forward from the offset basis, each target is undone backward
// through each suffix (h = (h ^ byte) * prime^-1, last byte first), and a candidate is a prefix and a (target, suffix)
// whose middle states are equal. The split can fall at any byte. Cost ~ |prefixes| + |targets| x |suffixes| steps;
// the smaller side goes into an in-memory table (batched if it exceeds -mem entries), the other side streams.
//
// 32-bit ids collide by chance: about prefixes x suffixes x targets / 2^32 raw hits are pure luck. Confirmation:
//   - pair column (default when present): a targets line `<wwise id> <thin32 hex>` (from the hash_lookup resource
//     B9EE36888EF19818, which pairs every Wwise name with its Stingray thin32) confirms a hit only if
//     murmur64(name) >> 32 equals the paired thin32 (false-confirm rate 2^-32 per raw hit);
//   - -confirm "play_%s,stop_%s,play_=>stop_": companion forms (`%s` = the candidate, `a=>b` = the candidate with its
//     first `a` replaced by `b`); a hit counts if at least -need forms also hash to a target (-need >= 1, default 1;
//     with -confirm, at most the number of forms).
//
// A hit is written when it is confirmed (by either rule). Without any confirmation all raw hits are written, up to
// -maxraw. With a pair column but no -confirm, the ids without a pair have no confirmation: their raw hits are written
// (how confirmed = raw) up to -maxraw of them, while the paired ids keep running.
// Output lines: `wwise<TAB>hex8<TAB>name<TAB>decimal id<TAB>how confirmed`.
//
// -mem is at most 2^32-1 (the table stores 32-bit ids within a batch).
//
// Targets file: one id per line, decimal (Wwise's native form) or 0x-hex, optionally followed by a thin32 hex pair;
// or `kind<TAB>32<TAB>hex8` lines. `#` lines and blank lines are skipped; a line whose id or pair does not parse is
// an error (reported with its line number).
package main

import (
	"bufio"
	"flag"
	"fmt"
	"math"
	"math/bits"
	"os"
	"runtime"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

const (
	fnvOff   = 2166136261
	fnvPrime = 16777619
)

var fnvInv uint32 // prime^-1 mod 2^32

func init() {
	x := uint32(fnvPrime) // Newton: x = x*(2 - p*x), doubles correct bits each step
	for i := 0; i < 5; i++ {
		x *= 2 - fnvPrime*x
	}
	if x*fnvPrime != 1 {
		panic("inverse")
	}
	fnvInv = x
}

func fnv1(b []byte) uint32 {
	h := uint32(fnvOff)
	for _, c := range b {
		h = h*fnvPrime ^ uint32(c)
	}
	return h
}

const mM = 0xc6a4a7935bd1e995

func le64(b []byte) uint64 {
	var w uint64
	for i := 0; i < 8 && i < len(b); i++ {
		w |= uint64(b[i]) << (8 * i)
	}
	return w
}

func murmur64(b []byte) uint64 {
	mix := func(k uint64) uint64 { k *= mM; k ^= k >> 47; k *= mM; return k }
	h := uint64(len(b)) * mM
	n := len(b) / 8
	for i := 0; i < n; i++ {
		h ^= mix(le64(b[i*8:]))
		h *= mM
	}
	if t := b[n*8:]; len(t) > 0 {
		h ^= le64(t)
		h *= mM
	}
	h ^= h >> 47
	h *= mM
	h ^= h >> 47
	return h
}

func fail(e any) { fmt.Fprintln(os.Stderr, "fnvmitm:", e); os.Exit(1) }

func readParts(path string) [][]byte {
	f, err := os.Open(path)
	if err != nil {
		fail(err)
	}
	defer f.Close()
	var out [][]byte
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
		out = append(out, []byte(strings.ToLower(l)))
	}
	if err := sc.Err(); err != nil {
		fail(fmt.Sprintf("%s: %v", path, err))
	}
	if len(out) == 0 {
		fail("empty part file " + path)
	}
	return out
}

func parseID(s string) (uint32, bool) {
	var v uint64
	var err error
	if strings.HasPrefix(s, "0x") || strings.HasPrefix(s, "0X") {
		v, err = strconv.ParseUint(s[2:], 16, 32)
	} else {
		v, err = strconv.ParseUint(s, 10, 32)
	}
	return uint32(v), err == nil
}

// readTargets returns the ids (in file order, deduplicated) and the thin32 pairs (nil if none).
func readTargets(path string) ([]uint32, map[uint32]uint32) {
	f, err := os.Open(path)
	if err != nil {
		fail(err)
	}
	defer f.Close()
	seen := map[uint32]bool{}
	var ids []uint32
	pair := map[uint32]uint32{}
	sc := bufio.NewScanner(f)
	ln := 0
	for sc.Scan() {
		ln++
		l := strings.TrimSpace(sc.Text())
		if l == "" || l[0] == '#' {
			continue
		}
		p := strings.Fields(l)
		var id uint32
		var ok bool
		if len(p) >= 3 && p[1] == "32" {
			var v uint64
			v, err = strconv.ParseUint(p[2], 16, 32)
			id, ok = uint32(v), err == nil
		} else if len(p) >= 3 {
			continue // other hash widths
		} else {
			id, ok = parseID(p[0])
			if ok && len(p) == 2 {
				t, err := strconv.ParseUint(p[1], 16, 32)
				if err != nil {
					fail(fmt.Sprintf("%s line %d: bad thin32 pair %q", path, ln, p[1]))
				}
				pair[id] = uint32(t)
			}
		}
		if !ok {
			fail(fmt.Sprintf("%s line %d: bad id: %q", path, ln, l))
		}
		if !seen[id] {
			seen[id] = true
			ids = append(ids, id)
		}
	}
	if err := sc.Err(); err != nil {
		fail(fmt.Sprintf("%s: %v", path, err))
	}
	if len(pair) == 0 {
		pair = nil
	}
	return ids, pair
}

// side: values = starts x product(parts); each part string is applied with step. ids are mixed radix
// (start, part1, ..., partk), last digit fastest.
type side struct {
	starts []uint32
	parts  [][][]byte
	back   bool // backward side: parts are the suffix parts reversed, strings reversed, step = undo
	radix  []uint64
	total  uint64
}

func newSide(starts []uint32, parts [][][]byte, back bool) *side {
	s := &side{starts: starts, back: back}
	if back {
		for i := len(parts) - 1; i >= 0; i-- {
			var rp [][]byte
			for _, w := range parts[i] {
				r := make([]byte, len(w))
				for j := range w {
					r[j] = w[len(w)-1-j]
				}
				rp = append(rp, r)
			}
			s.parts = append(s.parts, rp)
		}
	} else {
		s.parts = parts
	}
	n := 1 + len(s.parts)
	s.radix = make([]uint64, n)
	s.total = 1
	for i := n - 1; i >= 0; i-- {
		s.radix[i] = s.total
		l := len(starts)
		if i > 0 {
			l = len(s.parts[i-1])
		}
		hi, lo := bits.Mul64(s.total, uint64(l))
		if hi != 0 {
			fail("product too large (> 2^64)")
		}
		s.total = lo
	}
	return s
}

func (s *side) apply(h uint32, w []byte) uint32 {
	if s.back {
		for _, c := range w {
			h = (h ^ uint32(c)) * fnvInv
		}
	} else {
		for _, c := range w {
			h = h*fnvPrime ^ uint32(c)
		}
	}
	return h
}

func (s *side) digits(id uint64) []int {
	d := make([]int, len(s.radix))
	for i, r := range s.radix {
		d[i] = int(id / r)
		id %= r
	}
	return d
}

// walk calls fn(id, value) for every id in [lo, hi), in order.
func (s *side) walk(lo, hi uint64, fn func(id uint64, v uint32)) {
	if lo >= hi {
		return
	}
	k := len(s.parts)
	d := s.digits(lo)
	if k == 0 {
		for id := lo; id < hi; id++ {
			fn(id, s.starts[id])
		}
		return
	}
	st := make([]uint32, k) // st[i] = state after start and parts[0..i-1]
	from := 0
	id := lo
	last := s.parts[k-1]
	for {
		for i := from; i < k; i++ {
			if i == 0 {
				st[0] = s.starts[d[0]]
			} else {
				st[i] = s.apply(st[i-1], s.parts[i-1][d[i]])
			}
		}
		h := st[k-1]
		n := uint64(len(last) - d[k])
		if rem := hi - id; rem < n {
			n = rem
		}
		j0 := d[k]
		for j := 0; j < int(n); j++ {
			fn(id, s.apply(h, last[j0+j]))
			id++
		}
		if id >= hi {
			return
		}
		// carry
		d[k] = 0
		i := k - 1
		for ; i >= 0; i-- {
			d[i]++
			l := len(s.starts)
			if i > 0 {
				l = len(s.parts[i-1])
			}
			if d[i] < l {
				break
			}
			d[i] = 0
		}
		from = i
		if from < 0 {
			return
		}
	}
}

// strs returns the strings (in original name order) for a side id, and the start index.
func (s *side) strs(id uint64) (int, []byte) {
	d := s.digits(id)
	var out []byte
	if s.back {
		for i := len(s.parts) - 1; i >= 0; i-- {
			w := s.parts[i][d[i+1]]
			for j := len(w) - 1; j >= 0; j-- {
				out = append(out, w[j])
			}
		}
	} else {
		for i := range s.parts {
			out = append(out, s.parts[i][d[i+1]]...)
		}
	}
	return d[0], out
}

// parallel runs fn over [lo, hi) split into chunks across all CPUs.
func parallel(lo, hi uint64, fn func(a, b uint64)) {
	n := hi - lo
	nw := uint64(runtime.NumCPU())
	chunks := nw * 64
	if chunks > n {
		chunks = n
	}
	if chunks == 0 {
		return
	}
	var next atomic.Uint64
	var wg sync.WaitGroup
	for w := uint64(0); w < nw; w++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for {
				c := next.Add(1) - 1
				if c >= chunks {
					return
				}
				a := lo + n*c/chunks
				b := lo + n*(c+1)/chunks
				fn(a, b)
			}
		}()
	}
	wg.Wait()
}

type table struct {
	bits uint
	off  []uint32
	ent  []uint64 // value << 32 | (id - lo)
	lo   uint64
}

func buildTable(s *side, lo, hi uint64) *table {
	n := hi - lo
	b := uint(bits.Len64(n))
	if b > 3 {
		b -= 3 // ~8 entries per bucket
	}
	b = min(max(b, 8), 28)
	t := &table{bits: b, lo: lo, off: make([]uint32, (1<<b)+1), ent: make([]uint64, n)}
	sh := 32 - b
	cnt := t.off[1:]
	parallel(lo, hi, func(a, c uint64) {
		s.walk(a, c, func(_ uint64, v uint32) { atomic.AddUint32(&cnt[v>>sh], 1) })
	})
	var sum uint32
	for i := range cnt {
		c := cnt[i]
		cnt[i] = sum
		sum += c
	}
	// cnt[i] now = start of bucket i (= off[i+1]); fill advances it to the end of bucket i = start of i+1
	parallel(lo, hi, func(a, c uint64) {
		s.walk(a, c, func(id uint64, v uint32) {
			p := atomic.AddUint32(&cnt[v>>sh], 1) - 1
			t.ent[p] = uint64(v)<<32 | (id - lo)
		})
	})
	// shift: off[i] = start of bucket i
	t.off[0] = 0
	return t
}

func main() {
	split := flag.Int("split", -1, "number of prefix parts (default: all but the last)")
	mem := flag.Uint64("mem", 1<<28, "max table entries per batch (8 bytes each)")
	confirm := flag.String("confirm", "", "companion forms, comma-separated: `%s` template or `a=>b` substitution")
	need := flag.Int("need", 1, "companion forms that must also hit a target")
	nopair := flag.Bool("nopair", false, "ignore the thin32 pair column")
	maxraw := flag.Int64("maxraw", 100000, "stop after this many unconfirmed raw hits when no confirmation is available")
	flag.Parse()
	args := flag.Args()
	if len(args) < 4 {
		fmt.Fprintln(os.Stderr, "usage: fnvmitm [-split K] [-mem N] [-confirm forms] [-need N] [-nopair] [-maxraw N] <targets> <out.tsv> <part1> ... <partN>")
		os.Exit(2)
	}
	if *mem < 1 || *mem > math.MaxUint32 {
		fail(fmt.Sprintf("-mem must be 1 to %d (table entries hold 32-bit ids), got %d", uint64(math.MaxUint32), *mem))
	}
	if *need < 1 {
		fail(fmt.Sprintf("-need must be at least 1 (with 0 every hit would count as confirmed), got %d", *need))
	}
	ids, pair := readTargets(args[0])
	if len(ids) == 0 {
		fail("no 32-bit targets")
	}
	if *nopair {
		pair = nil
	}
	tset := make(map[uint32]bool, len(ids))
	for _, id := range ids {
		tset[id] = true
	}
	var forms []string
	if *confirm != "" {
		forms = strings.Split(strings.ToLower(*confirm), ",")
		if *need > len(forms) {
			fail(fmt.Sprintf("-need %d is more than the %d -confirm forms: nothing could be confirmed", *need, len(forms)))
		}
	}
	var parts [][][]byte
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
	fw := newSide([]uint32{fnvOff}, parts[:k], false)
	bw := newSide(ids, parts[k:], true)
	nS := float64(bw.total) / float64(len(ids))
	cand := float64(fw.total) * nS
	chance := cand * float64(len(ids)) / 4294967296
	fmt.Fprintf(os.Stderr, "fnvmitm: %.4g candidates = %d prefixes x %.0f suffixes; %d targets\n", cand, fw.total, nS, len(ids))
	var conf []string
	if pair != nil {
		conf = append(conf, fmt.Sprintf("thin32 pair (%d paired; false-confirm ~%.2g)", len(pair), chance/4294967296))
		if unpaired := len(ids) - len(pair); forms == nil && unpaired > 0 {
			conf = append(conf, fmt.Sprintf("none for the %d unpaired ids: their raw hits written (up to -maxraw %d)", unpaired, *maxraw))
		}
	}
	if forms != nil {
		p := float64(len(ids)) / 4294967296
		fc := 0.0 // P(at least need of len(forms) forms hit by chance)
		for j := *need; j <= len(forms); j++ {
			fc += binom(len(forms), j) * math.Pow(p, float64(j)) * math.Pow(1-p, float64(len(forms)-j))
		}
		conf = append(conf, fmt.Sprintf("%d of %d forms %v (false-confirm ~%.2g)", *need, len(forms), forms, chance*fc))
	}
	if conf == nil {
		conf = []string{fmt.Sprintf("none: all raw hits written (stops at -maxraw %d)", *maxraw)}
	}
	fmt.Fprintf(os.Stderr, "fnvmitm: expected chance hits %.3g; confirmation: %s\n", chance, strings.Join(conf, " or "))

	tab, str := fw, bw
	if bw.total < fw.total {
		tab, str = bw, fw
	}
	nb := (tab.total + *mem - 1) / *mem
	which := map[bool]string{false: "prefixes", true: "targets x suffixes"}
	fmt.Fprintf(os.Stderr, "fnvmitm: table = %s (%d entries, %d batch(es)), stream = %s (%d)\n",
		which[tab.back], tab.total, nb, which[str.back], str.total)

	out, err := os.OpenFile(args[1], os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0o644)
	if err != nil {
		fail(err)
	}
	defer out.Close()
	var mu sync.Mutex
	seen := map[string]bool{}
	var raw, found, rawUnpaired, skipUnpaired atomic.Int64
	stop := atomic.Bool{}
	hit := func(fid, bid uint64) {
		_, pre := fw.strs(fid)
		ti, suf := bw.strs(bid)
		T := ids[ti]
		name := append(append([]byte{}, pre...), suf...)
		if fnv1(name) != T {
			fail(fmt.Sprintf("internal: %q does not hash to %d", name, T))
		}
		raw.Add(1)
		how := ""
		if pair != nil {
			if pt, ok := pair[T]; ok && uint32(murmur64(name)>>32) == pt {
				how = "pair"
			}
		}
		if forms != nil && how == "" {
			var hits []string
			for _, f := range forms {
				var c string
				if a, b, ok := strings.Cut(f, "=>"); ok {
					if !strings.Contains(string(name), a) {
						continue
					}
					c = strings.Replace(string(name), a, b, 1)
				} else {
					c = strings.ReplaceAll(f, "%s", string(name))
				}
				if tset[fnv1([]byte(c))] {
					hits = append(hits, c)
				}
			}
			if len(hits) >= *need {
				how = "forms:" + strings.Join(hits, "|")
			}
		}
		if pair == nil && forms == nil {
			how = "raw"
			if raw.Load() > *maxraw {
				stop.Store(true)
				return
			}
		} else if forms == nil && how == "" {
			// pair column present but this id has no pair: no confirmation is available for it, so its raw hits
			// are written as for a run without confirmation (capped at -maxraw; the paired ids keep running)
			if _, ok := pair[T]; !ok {
				if rawUnpaired.Add(1) > *maxraw {
					skipUnpaired.Add(1)
					return
				}
				how = "raw"
			}
		}
		if how == "" {
			return
		}
		mu.Lock()
		defer mu.Unlock()
		if seen[string(name)] {
			return
		}
		seen[string(name)] = true
		found.Add(1)
		line := fmt.Sprintf("wwise\t%08x\t%s\t%d\t%s\n", T, name, T, how)
		out.WriteString(line)
		fmt.Print(line)
	}

	start := time.Now()
	var done atomic.Uint64
	tick := time.NewTicker(10 * time.Second)
	go func() {
		for range tick.C {
			el := time.Since(start).Seconds()
			d := float64(done.Load()) / float64(str.total*nb)
			fmt.Fprintf(os.Stderr, "fnvmitm: %.1f%%  %.3g effective cand/s  %d raw, %d confirmed\n",
				100*d, d*cand/el, raw.Load(), found.Load())
		}
	}()
	for b := uint64(0); b < nb && !stop.Load(); b++ {
		lo, hi := b**mem, min((b+1)**mem, tab.total)
		t0 := time.Now()
		t := buildTable(tab, lo, hi)
		if nb == 1 || b == 0 {
			fmt.Fprintf(os.Stderr, "fnvmitm: table batch built in %s\n", time.Since(t0).Round(time.Millisecond))
		}
		sh := 32 - t.bits
		parallel(0, str.total, func(a, c uint64) {
			if stop.Load() {
				return
			}
			str.walk(a, c, func(sid uint64, v uint32) {
				bk := v >> sh
				e0, e1 := t.off[bk], t.off[bk+1]
				for _, e := range t.ent[e0:e1] {
					if uint32(e>>32) == v {
						tid := t.lo + uint64(uint32(e))
						if tab.back {
							hit(sid, tid)
						} else {
							hit(tid, sid)
						}
					}
				}
			})
			done.Add(c - a)
		})
	}
	tick.Stop()
	el := time.Since(start).Seconds()
	fmt.Fprintf(os.Stderr, "fnvmitm: done %.2fs, %.3g effective cand/s, %d raw hits (%.3g expected by chance), %d written\n",
		el, cand/el, raw.Load(), chance, found.Load())
	if stop.Load() {
		fmt.Fprintln(os.Stderr, "fnvmitm: stopped early at -maxraw; add confirmation (pair column or -confirm)")
	}
	if n := skipUnpaired.Load(); n > 0 {
		fmt.Fprintf(os.Stderr, "fnvmitm: %d raw hits on unpaired ids not written (over -maxraw %d); add pairs or -confirm\n", n, *maxraw)
	}
}

func binom(n, k int) float64 {
	r := 1.0
	for i := 0; i < k; i++ {
		r = r * float64(n-i) / float64(i+1)
	}
	return r
}
