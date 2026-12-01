// reslist (read-only): prints "<name hex> <type hex>" for every resource of the given types (names like
// "shader_library" or 16-hex hashes), sorted, ready for resdump's stdin. Usage: reslist <data dir> <type>...
package main

import (
	"context"
	"fmt"
	"os"
	"sort"
	"strconv"

	"github.com/xypwn/filediver/stingray"
)

func main() {
	d, err := stingray.OpenDataDir(context.Background(), os.Args[1], nil)
	if err != nil {
		panic(err)
	}
	want := map[uint64]bool{}
	for _, t := range os.Args[2:] {
		if v, err := strconv.ParseUint(t, 16, 64); err == nil && len(t) == 16 {
			want[v] = true
		} else {
			want[stingray.Sum(t).Value] = true
		}
	}
	var lines []string
	for id := range d.Files {
		if want[id.Type.Value] {
			lines = append(lines, fmt.Sprintf("%016x %016x", id.Name.Value, id.Type.Value))
		}
	}
	sort.Strings(lines)
	for _, l := range lines {
		fmt.Println(l)
	}
}
