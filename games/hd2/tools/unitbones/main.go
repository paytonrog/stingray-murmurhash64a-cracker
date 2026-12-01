// unitbones (read-only): prints the bone/node name hashes (thin32) of every unit resource, as read by filediver's
// unit.LoadInfo: one "<unit name hex>\t<bone thin32 hex>" line per unit and joint (the unit's scene nodes, in joint
// order). A summary (units read, units that failed, distinct hashes) goes to stderr.
// Usage: unitbones <data dir> > pairs.tsv
package main

import (
	"bufio"
	"bytes"
	"context"
	"fmt"
	"os"
	"sort"

	"github.com/xypwn/filediver/stingray"
	"github.com/xypwn/filediver/stingray/unit"
)

func main() {
	if len(os.Args) != 2 {
		fmt.Fprintln(os.Stderr, "usage: unitbones <data dir> > pairs.tsv")
		os.Exit(2)
	}
	d, err := stingray.OpenDataDir(context.Background(), os.Args[1], nil)
	if err != nil {
		panic(err)
	}
	unitType := stingray.Sum("unit")
	var ids []stingray.FileID
	for id := range d.Files {
		if id.Type == unitType {
			ids = append(ids, id)
		}
	}
	sort.Slice(ids, func(i, j int) bool { return ids[i].Name.Value < ids[j].Name.Value })
	w := bufio.NewWriterSize(os.Stdout, 1<<20)
	defer w.Flush()
	distinct := map[uint32]bool{}
	failed := 0
	for _, id := range ids {
		data, err := d.Read(id, stingray.DataMain)
		if err != nil {
			failed++
			continue
		}
		info, err := unit.LoadInfo(bytes.NewReader(data))
		if err != nil {
			failed++
			continue
		}
		for _, b := range info.Bones {
			fmt.Fprintf(w, "%016x\t%08x\n", id.Name.Value, b.NameHash.Value)
			distinct[b.NameHash.Value] = true
		}
	}
	fmt.Fprintf(os.Stderr, "units %d, failed %d, distinct bone hashes %d\n", len(ids), failed, len(distinct))
}
