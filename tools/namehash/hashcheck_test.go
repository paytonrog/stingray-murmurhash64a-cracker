package main

import "testing"

func TestKnown(t *testing.T) {
	// values from work/<game>/public/name-hashes.tsv
	if h := murmur64([]byte("content/objectives/obj_common/oil_pump/non_objective_oil_pump_animated")); h != 0x5852b7d2f865966c {
		t.Fatalf("got %x", h)
	}
	if h := murmur64([]byte("action/Land_Heavy")); h != 0x5a5d397f6ec8a371 {
		t.Fatalf("got %x", h)
	}
	if h := murmur64([]byte("head")) >> 32; h != 0x8c5570c9 {
		t.Fatalf("thin got %x", h)
	}
}

func BenchmarkHash(b *testing.B) {
	s := []byte("content/fac_helldivers/vehicles/eagle/eagle_napalm")
	for i := 0; i < b.N; i++ {
		murmur64(s)
	}
}
