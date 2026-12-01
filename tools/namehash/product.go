package main

// Product mode: every concatenation of one line from each part file, hashed against the 64-bit targets.
//
//	namehash product <targets.tsv> <hits.tsv> <workers> <part1.txt> [<part2.txt> ...]
//
// A part file holds one alternative per line; a line "<empty>" stands for the empty string (optional part).
// Example (city levels): parts = folder prefixes, kinds, "_", sizes, numbers. Hits are written in hashprobe format
// (kind, hash, name) for mine_strings.py merge-hits. The work is split over the first part's lines (put a long list
// first, or pre-combine short leading parts).

import (
	"bufio"
	"fmt"
	"os"
	"time"
)

func runProduct(args []string) {
	targets, out := args[0], args[1]
	workers := parseWorkers(args[2])
	loadTargets(targets)
	var parts [][]string
	total := 1.0
	for _, p := range args[3:] {
		lines := readLines(p)
		for i, l := range lines {
			if l == "<empty>" {
				lines[i] = ""
			}
		}
		if len(lines) == 0 {
			fmt.Fprintf(os.Stderr, "empty part %s\n", p)
			os.Exit(1)
		}
		parts = append(parts, lines)
		total *= float64(len(lines))
	}
	fmt.Printf("product: %d parts, %.2fG candidates\n", len(parts), total/1e9)
	t0 := time.Now()
	found := map[uint64]string{}
	productInto(parts, workers, found)
	writeFound(out, found)
	fmt.Printf("product done %v, %d hits\n", time.Since(t0).Round(time.Second), len(found))
}

// runBatch: many products in one process (a rule stream written as "folders x names" pairs instead of text lines).
//
//	namehash batch <targets.tsv> <hits.tsv> <workers> <batch file>
//
// Batch file: one alternative per line ("<empty>" = empty string); a line holding only the byte 0x01 ends a part,
// a line holding only 0x02 ends a product. Every product is every concatenation of one line from each of its parts.
func runBatch(args []string) {
	targets, out := args[0], args[1]
	workers := parseWorkers(args[2])
	loadTargets(targets)
	f, err := os.Open(args[3])
	if err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 1<<26)
	t0 := time.Now()
	found := map[uint64]string{}
	var parts [][]string
	var cur []string
	jobs, total := 0, 0.0
	flush := func() {
		if len(cur) > 0 {
			parts = append(parts, cur)
			cur = nil
		}
		if len(parts) > 0 {
			n := 1.0
			for _, p := range parts {
				n *= float64(len(p))
			}
			jobs++
			total += n
			productInto(parts, workers, found)
		}
		parts = nil
	}
	for sc.Scan() {
		l := sc.Text()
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
	if err := sc.Err(); err != nil {
		die("%s: %v", args[3], err)
	}
	flush()
	writeFound(out, found)
	fmt.Printf("batch done %v: %d products, %.0f candidates, %d hits\n", time.Since(t0).Round(time.Millisecond), jobs, total, len(found))
}

func writeFound(out string, found map[uint64]string) {
	f, err := os.Create(out)
	if err != nil {
		die("%v", err)
	}
	w := bufio.NewWriter(f)
	for h, s := range found {
		fmt.Fprintf(w, "%s\t%016x\t%s\n", t64[h], h, s)
	}
	if err := w.Flush(); err != nil {
		die("%s: %v", out, err)
	}
	f.Close()
}

// productInto hashes every concatenation of one line from each part and records the target hits in found.
func productInto(parts [][]string, workers int, found map[uint64]string) {
	for _, p := range parts {
		if len(p) == 0 {
			return
		}
	}
	var mu = make(chan struct{}, 1)
	var rec func(buf []byte, k int)
	rec = func(buf []byte, k int) {
		if k == len(parts) {
			h := murmur64(buf)
			if _, ok := t64[h]; ok {
				mu <- struct{}{}
				if _, seen := found[h]; !seen {
					found[h] = string(buf)
				}
				<-mu
			}
			return
		}
		n := len(buf)
		for _, s := range parts[k] {
			rec(append(buf[:n], s...), k+1)
		}
	}
	parallel(len(parts[0]), workers, func(i int, buf []byte) []byte {
		buf = append(buf[:0], parts[0][i]...)
		rec(buf, 1)
		return buf
	})
}
