// hashprobe: read candidate names on stdin (one per line), print those whose MurmurHash64A (seed 0) is an
// unresolved 64-bit target: "<kind>\t<hash>\t<name>". Thin (32-bit) targets with -thin.
//
// targets.tsv: kind<TAB>64|32<TAB>hash lines; a bare 16-hex line is a 64-bit target of kind "resource". Blank lines
// and `#` lines are skipped; any other line is an error (reported with its line number). A candidate line over 1 MB
// is an error.
//
//	python gen.py | hashprobe targets.tsv [-thin]
package main

import (
	"bufio"
	"encoding/binary"
	"fmt"
	"os"
	"strconv"
	"strings"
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

func die(format string, a ...any) {
	fmt.Fprintf(os.Stderr, "hashprobe: "+format+"\n", a...)
	os.Exit(1)
}

func main() {
	if len(os.Args) < 2 {
		fmt.Fprintln(os.Stderr, "usage: hashprobe <targets.tsv> [-thin] < candidates")
		os.Exit(2)
	}
	thin := len(os.Args) > 2 && os.Args[2] == "-thin"
	t64, t32 := map[uint64]string{}, map[uint32]string{}
	f, err := os.Open(os.Args[1])
	if err != nil {
		panic(err)
	}
	sc := bufio.NewScanner(f)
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
			die("%s line %d: want kind<TAB>64|32<TAB>hash or a bare 16-hex hash: %q", os.Args[1], ln, l)
		}
		v, err := strconv.ParseUint(p[2], 16, 64)
		if err != nil {
			die("%s line %d: bad hash %q", os.Args[1], ln, p[2])
		}
		if p[1] == "64" {
			t64[v] = p[0]
		} else {
			t32[uint32(v)] = p[0]
		}
	}
	if err := sc.Err(); err != nil {
		die("%s: %v", os.Args[1], err)
	}
	in := bufio.NewScanner(os.Stdin)
	in.Buffer(make([]byte, 1<<20), 1<<20)
	out := bufio.NewWriter(os.Stdout)
	defer out.Flush()
	seen := map[uint64]bool{}
	n := 0
	for in.Scan() {
		b := in.Bytes()
		n++
		h := murmur64(b)
		if k, ok := t64[h]; ok && !seen[h] {
			seen[h] = true
			fmt.Fprintf(out, "%s\t%016x\t%s\n", k, h, b)
		}
		if thin {
			if k, ok := t32[uint32(h>>32)]; ok {
				fmt.Fprintf(out, "%s\t%08x\t%s\n", k, h>>32, b)
			}
		}
	}
	if err := in.Err(); err != nil {
		out.Flush()
		die("stdin after %d candidates: %v", n, err)
	}
	fmt.Fprintf(os.Stderr, "%d candidates, %d hits\n", n, len(seen))
}
