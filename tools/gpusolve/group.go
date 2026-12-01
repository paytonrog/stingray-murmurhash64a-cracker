package main

import (
	"fmt"
	"sort"
	"strconv"
	"strings"
)

// -group FILE: confirmation by two targets. Two targets of one group that solve from the SAME beginning, each with at
// least minGroupSolved solved bytes (all in -charset, as every solve), confirm each other: a second hash instead of
// a vocabulary. No vocabulary check is made for the group lines; the normal -vocab sorting of each hit still applies.
const minGroupSolved = 3

// parseGroups reads the -group lines: `hash<TAB>group` (the columns may be swapped: a 16-character column next to a
// shorter one is taken as the hash). bad counts the lines without a hex hash and a group.
func parseGroups(lines []string) (grp map[uint64]string, bad int) {
	grp = map[uint64]string{}
	for _, l := range lines {
		f := strings.Fields(l)
		if len(f) < 2 {
			bad++
			continue
		}
		a, b := f[0], f[1]
		if len(b) == 16 && len(a) != 16 {
			a, b = b, a
		}
		if v, err := strconv.ParseUint(a, 16, 64); err == nil {
			grp[v] = b
		} else {
			bad++
		}
	}
	return grp, bad
}

// groupConfirm collects the solves of grouped targets per (group, beginning).
type groupConfirm struct {
	grp     map[uint64]string            // target hash -> group
	byKey   map[string]map[uint64]string // group + "\x00" + beginning -> target hash -> name
	emitted map[string]bool              // names already written as group lines
}

func newGroupConfirm(grp map[uint64]string) *groupConfirm {
	return &groupConfirm{grp: grp, byKey: map[string]map[uint64]string{}, emitted: map[string]bool{}}
}

// add records one solve (target hash h, the full name, its beginning pre, u solved bytes) and returns the group
// lines `group:<g><TAB>hash<TAB>name` it completes: once a (group, beginning) has two targets, each of its names is
// returned once per run.
func (g *groupConfirm) add(h uint64, name, pre string, u int) []string {
	grp, ok := g.grp[h]
	if !ok || u < minGroupSolved {
		return nil
	}
	key := grp + "\x00" + pre
	m := g.byKey[key]
	if m == nil {
		m = map[uint64]string{}
		g.byKey[key] = m
	}
	m[h] = name
	if len(m) < 2 {
		return nil
	}
	var lines []string
	for th, tn := range m {
		if !g.emitted[tn] {
			g.emitted[tn] = true
			lines = append(lines, fmt.Sprintf("group:%s\t%016x\t%s", grp, th, tn))
		}
	}
	sort.Strings(lines)
	return lines
}
