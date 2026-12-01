// lockey: crack localization codenames. A string id is the thin hash (top 32 bits of MurmurHash64A) of a key such
// as "armorset_<core>_name"; the same core also gives "armorset_<core>_desc". For every core c in the product of the
// part files, lockey checks thin(prefix+c+sufA) against the A ids and, on a match, thin(prefix+c+sufB) against that
// entry's B ids, so a reported hit agrees on 64 bits.
//
//	lockey <pairs.tsv> <prefix> <sufA> <sufB> <workers> <part1.txt> [<part2.txt> ...]
//
// pairs.tsv: "<A id hex>\t<B id hex>[,<B id hex>...]\t<label>" per line. A part line "<empty>" is the empty string.
// Hits are printed as "<label>\t<core>". Work is split over the first part's lines. An empty part file makes the
// product empty (no cores, no hits). workers must be >= 1; a pairs line with a bad hex id is an error.
package main

import (
	"bufio"
	"encoding/binary"
	"fmt"
	"os"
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
		k := binary.LittleEndian.Uint64(b[i:]) * mix
		k ^= k >> 47
		h = (h ^ k*mix) * mix
	}
	if r := b[n:]; len(r) > 0 {
		var t uint64
		for i := len(r) - 1; i >= 0; i-- {
			t = t<<8 | uint64(r[i])
		}
		h = (h ^ t) * mix
	}
	h ^= h >> 47
	h *= mix
	return h ^ h>>47
}

func readLines(p string) []string {
	f, err := os.Open(p)
	if err != nil {
		panic(err)
	}
	defer f.Close()
	var out []string
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	for sc.Scan() {
		l := strings.TrimRight(sc.Text(), "\r")
		if l == "<empty>" {
			l = ""
		} else if l == "" {
			continue
		}
		out = append(out, l)
	}
	if err := sc.Err(); err != nil {
		fail(fmt.Sprintf("%s: %v", p, err))
	}
	return out
}

func fail(msg string) {
	fmt.Fprintln(os.Stderr, "lockey:", msg)
	os.Exit(1)
}

type entry struct {
	b     map[uint32]bool
	label string
}

func main() {
	if len(os.Args) < 7 {
		fmt.Fprintln(os.Stderr, "usage: lockey <pairs.tsv> <prefix> <sufA> <sufB> <workers> <part1.txt> [...]")
		os.Exit(2)
	}
	prefix, sufA, sufB := os.Args[2], os.Args[3], os.Args[4]
	workers, err := strconv.Atoi(os.Args[5])
	if err != nil || workers < 1 {
		fail(fmt.Sprintf("workers must be a number >= 1, got %q", os.Args[5]))
	}
	targets := map[uint32][]entry{}
	for _, l := range readLines(os.Args[1]) {
		p := strings.Split(l, "\t")
		if len(p) < 3 {
			continue
		}
		a, err := strconv.ParseUint(p[0], 16, 32)
		if err != nil {
			fail(fmt.Sprintf("%s: bad A id %q", os.Args[1], p[0]))
		}
		e := entry{b: map[uint32]bool{}, label: p[2]}
		for _, x := range strings.Split(p[1], ",") {
			v, err := strconv.ParseUint(x, 16, 32)
			if err != nil {
				fail(fmt.Sprintf("%s: bad B id %q", os.Args[1], x))
			}
			e.b[uint32(v)] = true
		}
		targets[uint32(a)] = append(targets[uint32(a)], e)
	}
	var parts [][]string
	total := 1.0
	for _, p := range os.Args[6:] {
		l := readLines(p)
		parts = append(parts, l)
		total *= float64(len(l))
	}
	if total == 0 {
		parts[0] = nil // an empty part file makes the product empty (as an empty first part always did): no work
	}
	fmt.Fprintf(os.Stderr, "lockey: %d targets, %.2fG cores\n", len(targets), total/1e9)
	start := time.Now()
	jobs := make(chan string, 1024)
	var mu sync.Mutex
	out := bufio.NewWriter(os.Stdout)
	hits := 0
	var wg sync.WaitGroup
	for w := 0; w < workers; w++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			bufA := make([]byte, 0, 512)
			core := make([]byte, 0, 256)
			idx := make([]int, len(parts))
			for first := range jobs {
				for i := range idx {
					idx[i] = 0
				}
				for {
					core = append(core[:0], first...)
					for i := 1; i < len(parts); i++ {
						core = append(core, parts[i][idx[i]]...)
					}
					bufA = append(append(append(bufA[:0], prefix...), core...), sufA...)
					if es, ok := targets[uint32(murmur64(bufA)>>32)]; ok {
						bufB := append(append(append([]byte{}, prefix...), core...), sufB...)
						hb := uint32(murmur64(bufB) >> 32)
						for _, e := range es {
							if e.b[hb] {
								mu.Lock()
								fmt.Fprintf(out, "%s\t%s\n", e.label, core)
								out.Flush()
								hits++
								mu.Unlock()
							}
						}
					}
					// advance the odometer over parts 1..n-1
					i := len(parts) - 1
					for i >= 1 {
						idx[i]++
						if idx[i] < len(parts[i]) {
							break
						}
						idx[i] = 0
						i--
					}
					if i < 1 {
						break
					}
				}
			}
		}()
	}
	for _, f := range parts[0] {
		jobs <- f
	}
	close(jobs)
	wg.Wait()
	out.Flush()
	fmt.Fprintf(os.Stderr, "lockey done %s, %d hits\n", time.Since(start).Round(time.Second), hits)
}
