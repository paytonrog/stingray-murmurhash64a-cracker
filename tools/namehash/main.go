// namehash: hash strings from the game files (and pieces and combinations of them) with MurmurHash64A (seed 0)
// against unresolved 64-bit names and their 32-bit "thin" halves. CPU, multi-threaded.
//
//	namehash <strings.txt> <targets.tsv> <dirs.txt> <out hits.tsv> [workers]                  full round
//	namehash <strings.txt> <targets.tsv> <dirs.txt> <out hits.tsv> <workers> -incr <state dir> [-gpu-parts <dir>]
//	                                                                         incremental round (incr.go)
//	namehash product <targets.tsv> <hits.tsv> <workers> <part1.txt> [part2.txt ...]          product.go
//	namehash batch <targets.tsv> <hits.tsv> <workers> <batch file>                           product.go
//
// Full round phases: 1 strings + variants + path prefixes + tokens; 2 folder x name token (d/t, d/t/t);
// 3 pairs of common tokens (a_b) — 64-bit over the top 20000, 32-bit only over the top 3000 (false-hit control);
// 4-7 optional, from files next to targets.tsv (see below). Hits: kind<TAB>bits<TAB>hash hex<TAB>phase<TAB>string,
// one per (bits, hash, string); the file is overwritten.
//
// targets.tsv: kind<TAB>64|32<TAB>hash lines; a bare 16-hex line is a 64-bit target of kind "resource". Blank lines
// and `#` lines are skipped; any other line is an error (reported with its line number). workers must be >= 1.
// A line over 1 MB in an input file (strings, dirs, product part files, the optional files next to targets.tsv) is
// an error; a batch file allows lines up to 64 MB.
package main

import (
	"bufio"
	"encoding/binary"
	"fmt"
	"os"
	"regexp"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"
)

const mix = 0xc6a4a7935bd1e995

func murmur64(b []byte) uint64 {
	h := uint64(len(b)) * mix
	n := len(b) / 8 * 8
	for i := 0; i < n; i += 8 {
		k := binary.LittleEndian.Uint64(b[i:])
		k *= mix
		k ^= k >> 47
		k *= mix
		h ^= k
		h *= mix
	}
	if r := b[n:]; len(r) > 0 {
		var t uint64
		for i := len(r) - 1; i >= 0; i-- {
			t = t<<8 | uint64(r[i])
		}
		h ^= t
		h *= mix
	}
	h ^= h >> 47
	h *= mix
	h ^= h >> 47
	return h
}

type hit struct {
	bits  int
	hash  uint64
	phase int
	s     string
}

var (
	t64   = map[uint64]string{}
	t32   = map[uint32]string{}
	mu    sync.Mutex
	hits  = map[string]hit{} // key bits:hash:string
	count [4]uint64
)

func record(bits int, h uint64, phase int, s string) {
	key := fmt.Sprintf("%d:%x:%s", bits, h, s)
	mu.Lock()
	if _, ok := hits[key]; !ok {
		hits[key] = hit{bits, h, phase, s}
	}
	mu.Unlock()
}

// test one candidate; allow32 controls whether thin hits are recorded
func test(b []byte, phase int, allow32 bool) {
	h := murmur64(b)
	if _, ok := t64[h]; ok {
		record(64, h, phase, string(b))
	}
	if allow32 {
		if _, ok := t32[uint32(h>>32)]; ok {
			record(32, h>>32, phase, string(b))
		}
	}
}

func parallel(n int, workers int, fn func(i int, buf []byte) []byte) {
	var wg sync.WaitGroup
	ch := make(chan int, 1024)
	for w := 0; w < workers; w++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			buf := make([]byte, 0, 512)
			for i := range ch {
				buf = fn(i, buf)
			}
		}()
	}
	for i := 0; i < n; i++ {
		ch <- i
	}
	close(ch)
	wg.Wait()
}

var tokSplit = regexp.MustCompile(`[^A-Za-z0-9_]+`)
var nameTok = regexp.MustCompile(`^[a-z][a-z0-9_]{2,48}$`)
var shortTok = regexp.MustCompile(`^[A-Za-z][A-Za-z0-9]{1,20}$`)
var ext = regexp.MustCompile(`\.\w{1,12}$`)

func main() {
	if len(os.Args) > 5 && os.Args[1] == "product" {
		runProduct(os.Args[2:])
		return
	}
	if len(os.Args) > 5 && os.Args[1] == "batch" {
		runBatch(os.Args[2:])
		return
	}
	if len(os.Args) < 5 {
		fmt.Fprintln(os.Stderr, "usage: namehash <strings.txt> <targets.tsv> <dirs.txt> <out hits.tsv> [workers] [-incr <state dir> [-gpu-parts <dir>]]\n"+
			"       namehash product <targets.tsv> <hits.tsv> <workers> <part1.txt> [part2.txt ...]\n"+
			"       namehash batch <targets.tsv> <hits.tsv> <workers> <batch file>")
		os.Exit(2)
	}
	workers := runtime.NumCPU()
	if len(os.Args) > 5 {
		workers = parseWorkers(os.Args[5])
	}
	if len(os.Args) > 7 && os.Args[6] == "-incr" {
		gpuParts := ""
		if len(os.Args) > 9 && os.Args[8] == "-gpu-parts" {
			gpuParts = os.Args[9]
		}
		runIncr(os.Args[1], os.Args[2], os.Args[3], os.Args[4], workers, os.Args[7], gpuParts)
		return
	}
	t0 := time.Now()
	loadTargets(os.Args[2])
	var sc *bufio.Scanner
	// strings
	var strs []string
	sf, err := os.Open(os.Args[1])
	if err != nil {
		die("%v", err)
	}
	sc = bufio.NewScanner(sf)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	for sc.Scan() {
		strs = append(strs, sc.Text())
	}
	if err := sc.Err(); err != nil {
		die("%s: %v", os.Args[1], err)
	}
	sf.Close()
	// known names and their variants from earlier rounds (feedback)
	strs = append(strs, readLines(strings.TrimSuffix(os.Args[2], "targets.tsv")+"extra_strings.txt")...)
	// strings from further files or folders (mine_strings.py extract-more)
	strs = append(strs, readLines(strings.TrimSuffix(os.Args[2], "targets.tsv")+"strings_more.txt")...)
	fmt.Printf("targets %d/%d, strings %d, workers %d\n", len(t64), len(t32), len(strs), workers)

	// phase 1
	tokCount := map[string]int{}
	dirSet := map[string]bool{}
	var tmu sync.Mutex
	parallel(len(strs), workers, func(i int, buf []byte) []byte {
		s := strs[i]
		vars := []string{s, strings.ToLower(s), strings.Trim(s, "./: "), ext.ReplaceAllString(s, "")}
		for _, v := range vars {
			if v != "" {
				test([]byte(v), 1, true)
			}
		}
		localDirs := []string{}
		if strings.Contains(s, "/") {
			parts := strings.Split(strings.Trim(s, "/"), "/")
			for j := 1; j < len(parts); j++ {
				pre := strings.Join(parts[:j], "/")
				test([]byte(pre), 1, true)
				localDirs = append(localDirs, pre)
			}
			for _, seg := range parts {
				test([]byte(seg), 1, true)
			}
		}
		toks := tokSplit.Split(s, -1)
		tmu.Lock()
		for _, d := range localDirs {
			dirSet[d] = true
		}
		for _, t := range toks {
			if len(t) >= 3 && len(t) <= 60 {
				tokCount[t]++
			}
		}
		tmu.Unlock()
		return buf
	})
	fmt.Printf("phase 1 done %v, %d hits, %d tokens, %d dirs from strings\n", time.Since(t0).Round(time.Second), len(hits), len(tokCount), len(dirSet))

	toks := make([]string, 0, len(tokCount))
	for t := range tokCount {
		toks = append(toks, t)
	}
	parallel(len(toks), workers, func(i int, buf []byte) []byte {
		test([]byte(toks[i]), 1, true)
		test([]byte(strings.ToLower(toks[i])), 1, true)
		return buf
	})
	fmt.Printf("tokens done %v, %d hits\n", time.Since(t0).Round(time.Second), len(hits))

	// phase 2: folders x name tokens (64-bit only: thin hits from 10^9+ candidates would be mostly chance)
	df, err := os.Open(os.Args[3])
	if err != nil {
		die("%v", err)
	}
	sc = bufio.NewScanner(df)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	for sc.Scan() {
		if sc.Text() != "" {
			dirSet[sc.Text()] = true
		}
	}
	if err := sc.Err(); err != nil {
		die("%s: %v", os.Args[3], err)
	}
	df.Close()
	var dirs []string
	for d := range dirSet {
		if strings.HasPrefix(d, "content/") || strings.HasPrefix(d, "packages/") {
			dirs = append(dirs, d)
		}
	}
	var names []string
	for _, t := range toks {
		lt := strings.ToLower(t)
		if nameTok.MatchString(lt) {
			names = append(names, lt)
		}
	}
	sort.Strings(names)
	names = dedup(names)
	fmt.Printf("phase 2: %d dirs x %d names = %.1fG candidates x2\n", len(dirs), len(names), float64(len(dirs))*float64(len(names))/1e9)
	parallel(len(dirs), workers, func(i int, buf []byte) []byte {
		d := dirs[i]
		for _, n := range names {
			buf = append(buf[:0], d...)
			buf = append(buf, '/')
			buf = append(buf, n...)
			test(buf, 2, false)
			buf = append(buf, '/')
			buf = append(buf, n...)
			test(buf, 2, false)
		}
		return buf
	})
	fmt.Printf("phase 2 done %v, %d hits\n", time.Since(t0).Round(time.Second), len(hits))

	// phase 3: token pairs
	type tc struct {
		t string
		n int
	}
	var ranked []tc
	for t, n := range tokCount {
		if shortTok.MatchString(t) {
			ranked = append(ranked, tc{t, n})
		}
	}
	sort.Slice(ranked, func(a, b int) bool { return ranked[a].n > ranked[b].n })
	top := 20000
	if len(ranked) < top {
		top = len(ranked)
	}
	parallel(top, workers, func(i int, buf []byte) []byte {
		a := ranked[i].t
		for j := 0; j < top; j++ {
			buf = append(buf[:0], a...)
			buf = append(buf, '_')
			buf = append(buf, ranked[j].t...)
			test(buf, 3, i < 3000 && j < 3000)
		}
		return buf
	})
	fmt.Printf("phase 3 done %v, %d hits\n", time.Since(t0).Round(time.Second), len(hits))

	// optional extra phases, from files next to the targets (skipped when absent):
	// prefixes.txt (state machine layers: "action" -> action/<token>), focus_dirs.txt (folders of unresolved
	// entities: <dir>/<a>_<b>[/<a>_<b>]), zone_words.txt (words of resolved zone names, with side/part affixes)
	base := strings.TrimSuffix(os.Args[2], "targets.tsv")
	if pre := readLines(base + "prefixes.txt"); len(pre) > 0 {
		parallel(len(pre), workers, func(i int, buf []byte) []byte {
			for _, t := range toks {
				buf = append(append(append(buf[:0], pre[i]...), '/'), t...)
				test(buf, 4, false)
			}
			return buf
		})
		fmt.Printf("phase 4 (layer/token, %d prefixes) done %v, %d hits\n", len(pre), time.Since(t0).Round(time.Second), len(hits))
	}
	if fd := readLines(base + "focus_dirs.txt"); len(fd) > 0 {
		pairTop := 20000
		if len(names) < pairTop {
			pairTop = len(names)
		}
		// most frequent name tokens
		sort.Slice(names, func(a, b int) bool { return tokCount[names[a]] > tokCount[names[b]] })
		top := names[:pairTop]
		parallel(len(fd), workers, func(i int, buf []byte) []byte {
			d := fd[i]
			for _, a := range top {
				for _, b := range top {
					buf = append(append(append(append(append(buf[:0], d...), '/'), a...), '_'), b...)
					test(buf, 5, false)
					n := len(buf) - len(d) - 1
					buf = append(buf, '/')
					buf = append(buf, buf[len(d)+1:len(d)+1+n]...)
					test(buf, 5, false)
				}
			}
			return buf
		})
		fmt.Printf("phase 5 (%d dirs x %d^2 pairs) done %v, %d hits\n", len(fd), pairTop, time.Since(t0).Round(time.Second), len(hits))
	}
	if zw := readLines(base + "zone_words.txt"); len(zw) > 0 {
		aff := []string{"left", "right", "l", "r", "front", "back", "rear", "upper", "lower", "top", "bottom", "mid",
			"inner", "outer", "armor", "armour", "plate", "weakspot", "weak", "joint", "main", "base", "side",
			"fl", "fr", "bl", "br", "1", "2", "3", "4", "01", "02", "03", "04", "a", "b", "c", "d"}
		parallel(len(zw), workers, func(i int, buf []byte) []byte {
			w := zw[i]
			for _, a := range aff {
				for _, c := range []string{a + "_" + w, w + "_" + a, a + w, w + a} {
					test([]byte(c), 6, true)
				}
				for _, b := range aff {
					test([]byte(a+"_"+w+"_"+b), 6, true)
					test([]byte(a+"_"+b+"_"+w), 6, true)
				}
			}
			for _, v := range zw {
				test([]byte(w+"_"+v), 6, true)
			}
			return buf
		})
		fmt.Printf("phase 6 (zone affixes, %d words) done %v, %d hits\n", len(zw), time.Since(t0).Round(time.Second), len(hits))
	}

	// phase 7: per archive, known folders (+ texture/material/animation subfolders) x neighbour base names (also
	// with an m_ prefix) x learned suffixes (64-bit only)
	if groups := readLines(base + "archive_groups.txt"); len(groups) > 0 {
		sufs := readLines(base + "suffixes.txt")
		sufs = append([]string{""}, sufs...)
		subs := []string{"", "/textures", "/textures_packed", "/texture_packed", "/materials", "/material", "/animation", "/animations"}
		parallel(len(groups), workers, func(i int, buf []byte) []byte {
			g := strings.Split(groups[i], "|") // archive id | folders | base names
			if len(g) != 3 {
				return buf
			}
			ds, bs := strings.Split(g[1], "\t"), strings.Split(g[2], "\t")
			for _, d := range ds {
				for _, sub := range subs {
					for _, b := range bs {
						for _, pre := range []string{"", "m_"} {
							for _, s := range sufs {
								buf = append(append(append(append(append(append(buf[:0], d...), sub...), '/'), pre...), b...), s...)
								test(buf, 7, false)
							}
						}
					}
				}
			}
			return buf
		})
		fmt.Printf("phase 7 (%d archive groups) done %v, %d hits\n", len(groups), time.Since(t0).Round(time.Second), len(hits))
	}

	writeHits(os.Args[4])
	fmt.Printf("wrote %d hits in %v\n", len(hits), time.Since(t0).Round(time.Second))
}

func loadTargets(path string) {
	tf, err := os.Open(path)
	if err != nil {
		panic(err)
	}
	defer tf.Close()
	sc := bufio.NewScanner(tf)
	ln := 0
	for sc.Scan() {
		ln++
		l := strings.TrimSpace(sc.Text())
		if l == "" || l[0] == '#' {
			continue
		}
		p := strings.Split(l, "\t")
		if len(p) == 1 && len(p[0]) == 16 {
			p = []string{"resource", "64", p[0]} // bare 16-hex line: a 64-bit target
		}
		if len(p) < 3 {
			die("%s line %d: want kind<TAB>64|32<TAB>hash or a bare 16-hex hash: %q", path, ln, l)
		}
		v, err := strconv.ParseUint(p[2], 16, 64)
		if err != nil {
			die("%s line %d: bad hash %q", path, ln, p[2])
		}
		if p[1] == "64" {
			t64[v] = p[0]
		} else {
			t32[uint32(v)] = p[0]
		}
	}
	if err := sc.Err(); err != nil {
		die("%s: %v", path, err)
	}
}

func writeHits(path string) {
	of, err := os.Create(path)
	if err != nil {
		die("%v", err)
	}
	w := bufio.NewWriter(of)
	for _, h := range hits {
		kind := ""
		if h.bits == 64 {
			kind = t64[h.hash]
		} else {
			kind = t32[uint32(h.hash)]
		}
		fmt.Fprintf(w, "%s\t%d\t%x\t%d\t%s\n", kind, h.bits, h.hash, h.phase, h.s)
	}
	if err := w.Flush(); err != nil {
		die("%s: %v", path, err)
	}
	of.Close()
}

func die(format string, a ...any) {
	fmt.Fprintf(os.Stderr, "namehash: "+format+"\n", a...)
	os.Exit(1)
}

// parseWorkers: the workers argument, a number >= 1 (0 workers would wait forever).
func parseWorkers(s string) int {
	n, err := strconv.Atoi(s)
	if err != nil || n < 1 {
		die("workers must be a number >= 1, got %q", s)
	}
	return n
}

// readLines returns the non-empty trimmed lines of a file; a file that cannot be opened gives none (the optional
// inputs). A line over 1 MB is an error.
func readLines(path string) []string {
	f, err := os.Open(path)
	if err != nil {
		return nil
	}
	defer f.Close()
	var out []string
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	for sc.Scan() {
		if t := strings.TrimSpace(sc.Text()); t != "" {
			out = append(out, t)
		}
	}
	if err := sc.Err(); err != nil {
		die("%s: %v", path, err)
	}
	return out
}

func dedup(s []string) []string {
	out := s[:0]
	for i, x := range s {
		if i == 0 || x != s[i-1] {
			out = append(out, x)
		}
	}
	return out
}
