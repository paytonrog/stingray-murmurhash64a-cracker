// resdump (read-only): writes the raw main data of resources listed as "<name hex> <type hex>" lines on stdin
// into <out dir>/<name>.<type>. Usage: resdump <data dir> <out dir> [all] < list
// With "all", the stream and GPU data too (<name>.<type>.stream / .gpu, when present).
package main

import (
	"bufio"
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strconv"
	"strings"

	"github.com/xypwn/filediver/stingray"
)

func main() {
	d, err := stingray.OpenDataDir(context.Background(), os.Args[1], nil)
	if err != nil {
		panic(err)
	}
	sc := bufio.NewScanner(os.Stdin)
	n := 0
	for sc.Scan() {
		f := strings.Fields(sc.Text())
		if len(f) != 2 {
			continue
		}
		nv, e1 := strconv.ParseUint(f[0], 16, 64)
		tv, e2 := strconv.ParseUint(f[1], 16, 64)
		if e1 != nil || e2 != nil {
			continue
		}
		data, err := d.Read(stingray.NewFileID(stingray.Hash{Value: nv}, stingray.Hash{Value: tv}), stingray.DataMain)
		if err != nil {
			continue
		}
		base := filepath.Join(os.Args[2], fmt.Sprintf("%016x.%016x", nv, tv))
		os.WriteFile(base, data, 0o644)
		if len(os.Args) > 3 && os.Args[3] == "all" {
			for _, part := range []struct {
				t   stingray.DataType
				ext string
			}{{stingray.DataStream, ".stream"}, {stingray.DataGPU, ".gpu"}} {
				if b, err := d.Read(stingray.NewFileID(stingray.Hash{Value: nv}, stingray.Hash{Value: tv}), part.t); err == nil && len(b) > 0 {
					os.WriteFile(base+part.ext, b, 0o644)
				}
			}
		}
		n++
	}
	fmt.Println("dumped", n)
}
