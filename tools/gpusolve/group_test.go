package main

import (
	"reflect"
	"testing"
)

// The -group logic runs on the host, so it is tested here without a GPU.

func TestParseGroups(t *testing.T) {
	grp, bad := parseGroups([]string{
		"00000000000000aa\tg1",
		"g2\t00000000000000bb", // swapped columns
		"onlyone",
		"nothex!!\tg3",
	})
	want := map[uint64]string{0xaa: "g1", 0xbb: "g2"}
	if !reflect.DeepEqual(grp, want) || bad != 2 {
		t.Fatalf("parseGroups = %v, %d bad; want %v, 2 bad", grp, bad, want)
	}
}

func TestGroupConfirmNeedsTwoTargetsOfOneGroup(t *testing.T) {
	g := newGroupConfirm(map[uint64]string{1: "g", 2: "g", 3: "h"})
	if l := g.add(1, "pre/abc", "pre/", 3); l != nil {
		t.Fatalf("one target alone confirmed: %v", l)
	}
	if l := g.add(3, "pre/xyz", "pre/", 3); l != nil {
		t.Fatalf("a target of another group confirmed: %v", l)
	}
	if l := g.add(2, "other/qrs", "other/", 3); l != nil {
		t.Fatalf("a different beginning confirmed: %v", l)
	}
	got := g.add(2, "pre/qrs", "pre/", 4)
	want := []string{"group:g\t0000000000000001\tpre/abc", "group:g\t0000000000000002\tpre/qrs"}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("add = %q; want %q", got, want)
	}
	if l := g.add(2, "pre/qrs", "pre/", 4); l != nil {
		t.Fatalf("a name was written twice: %v", l)
	}
}

func TestGroupConfirmNeedsThreeSolvedBytes(t *testing.T) {
	g := newGroupConfirm(map[uint64]string{1: "g", 2: "g", 9: "g"})
	g.add(1, "pre/ab", "pre/", 2)
	if l := g.add(2, "pre/xyz", "pre/", 3); l != nil {
		t.Fatalf("a 2-byte solve counted: %v", l)
	}
	if l := g.add(7, "pre/zzz", "pre/", 8); l != nil {
		t.Fatalf("a target outside every group counted: %v", l)
	}
	if l := g.add(9, "pre/uvw", "pre/", 3); len(l) != 2 {
		t.Fatalf("two 3-byte solves of one group did not confirm: %v", l)
	}
}
