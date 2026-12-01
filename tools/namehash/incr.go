package main

// Incremental round: only candidates with at least one part that is new since the last round (state directory).
//
//	namehash <strings.txt> <targets.tsv> <dirs.txt> <hits.tsv> <workers> -incr <state dir>
//
// Base strings (strings.txt, strings_more.txt) are taken as fully tried; what changes between rounds is the extra
// input that mine_strings.py targets writes from the known names: extra_strings.txt, dirs.txt, prefixes.txt,
// zone_words.txt, archive_groups.txt (id|folders|bases), suffixes.txt. New = current minus the state's copy.
// After the round the state is replaced by the current inputs. A state file that cannot be written is reported on
// stderr and the exit status is 1 (the hits file is written first).
//
// With -gpu-parts <dir> the 64-bit product phases are not hashed here but written as GPU work into <dir>, listed in
// <dir>/jobs.txt, one job per line:
//
//	<part1>\t<part2>[\t...]        a product of part files (gpuprod / namehash product)
//	batch\t<batch file>\t<cands>   a batch file of many products (gpuprod -batch / namehash batch)
//
// Phase 2 (folders x names) and phase 4 (layer prefixes x tokens) are product jobs, phase 7 (archive groups) is
// batch files of about batchCap candidates each, one product per group and kind of newness. Phases 1 and 6 (strings,
// tokens, zone-word affixes) stay on the CPU: they test 32-bit thin hashes too and stay small (bounded by the new
// strings and tokens and by zone_words.txt x 3198). The state of the round is then written to <dir>/state/ instead
// of the state directory: the caller moves it into the state directory once it has recorded the jobs (gpuloop keeps
// them as pending until they have run), so a crash in between leaves the old state and the items are tried again.

import (
	"bufio"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"
)

func set(xs []string) map[string]bool {
	m := make(map[string]bool, len(xs))
	for _, x := range xs {
		m[x] = true
	}
	return m
}

func minus(cur []string, prev map[string]bool) []string {
	var out []string
	for _, x := range cur {
		if !prev[x] {
			out = append(out, x)
		}
	}
	return out
}

func tokensOf(lines []string, into map[string]bool) {
	for _, s := range lines {
		for _, t := range tokSplit.Split(s, -1) {
			if len(t) >= 3 && len(t) <= 60 {
				into[t] = true
			}
		}
	}
}

func pathDirs(lines []string, into map[string]bool) {
	for _, s := range lines {
		if !strings.Contains(s, "/") {
			continue
		}
		parts := strings.Split(strings.Trim(s, "/"), "/")
		for j := 1; j < len(parts); j++ {
			d := strings.Join(parts[:j], "/")
			if strings.HasPrefix(d, "content/") || strings.HasPrefix(d, "packages/") {
				into[d] = true
			}
		}
	}
}

func lowerNames(toks map[string]bool) []string {
	seen := map[string]bool{}
	var out []string
	for t := range toks {
		lt := strings.ToLower(t)
		if nameTok.MatchString(lt) && !seen[lt] {
			seen[lt] = true
			out = append(out, lt)
		}
	}
	return out
}

func parseGroups(lines []string) map[string][2][]string {
	m := map[string][2][]string{}
	for _, l := range lines {
		g := strings.Split(l, "|")
		if len(g) == 3 {
			m[g[0]] = [2][]string{strings.Split(g[1], "\t"), strings.Split(g[2], "\t")}
		}
	}
	return m
}

// copyFile copies src to dst. A missing src (an optional input) is skipped; any other error is returned.
func copyFile(src, dst string) error {
	b, err := os.ReadFile(src)
	if os.IsNotExist(err) {
		return nil
	}
	if err != nil {
		return err
	}
	return os.WriteFile(dst, b, 0o644)
}

// scanLines streams the non-empty trimmed lines of a file (none if it cannot be opened; a line over 1 MB is an error).
func scanLines(path string, fn func(string)) {
	f, err := os.Open(path)
	if err != nil {
		return
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	sc.Buffer(make([]byte, 1<<20), 1<<20)
	for sc.Scan() {
		if t := strings.TrimSpace(sc.Text()); t != "" {
			fn(t)
		}
	}
	if err := sc.Err(); err != nil { // a line over 1 MB
		die("%s: %v", path, err)
	}
}

func writeLines(path string, lines []string, deco func(string) string) {
	f, err := os.Create(path)
	if err != nil {
		fmt.Fprintln(os.Stderr, "namehash:", err)
		os.Exit(1)
	}
	w := bufio.NewWriter(f)
	for _, l := range lines {
		if deco != nil {
			l = deco(l)
		}
		w.WriteString(l + "\n")
	}
	if err := w.Flush(); err != nil {
		die("%s: %v", path, err)
	}
	if err := f.Close(); err != nil {
		die("%s: %v", path, err)
	}
}

// baseTokDirs returns the tokens and folders of the base strings. They are cached in the state dir (keyed by the
// files' sizes and mtimes), so a round streams the ~48M base lines only when they change instead of holding them
// all in memory every round.
func baseTokDirs(paths []string, state string) (map[string]bool, map[string]bool) {
	key := ""
	for _, p := range paths {
		if fi, err := os.Stat(p); err == nil {
			key += fmt.Sprintf("%s %d %d\n", filepath.Base(p), fi.Size(), fi.ModTime().UnixNano())
		}
	}
	tokP, dirP, keyP := filepath.Join(state, "base_toks.txt"), filepath.Join(state, "base_dirs.txt"), filepath.Join(state, "base_key.txt")
	toks, dirs := map[string]bool{}, map[string]bool{}
	if b, err := os.ReadFile(keyP); err == nil && string(b) == key {
		scanLines(tokP, func(s string) { toks[s] = true })
		scanLines(dirP, func(s string) { dirs[s] = true })
		if len(toks) > 0 {
			return toks, dirs
		}
	}
	for _, p := range paths {
		scanLines(p, func(s string) {
			one := []string{s}
			tokensOf(one, toks)
			pathDirs(one, dirs)
		})
	}
	os.MkdirAll(state, 0o755)
	keys := func(m map[string]bool) []string {
		out := make([]string, 0, len(m))
		for k := range m {
			out = append(out, k)
		}
		return out
	}
	writeLines(tokP, keys(toks), nil)
	writeLines(dirP, keys(dirs), nil)
	if err := os.WriteFile(keyP, []byte(key), 0o644); err != nil {
		die("cannot save the state: %v", err)
	}
	return toks, dirs
}

// batchCap: a phase 7 batch file is closed once it holds this many candidates (a few seconds of GPU time each, so
// gpuloop's per-job time cap never cuts one).
const batchCap = 3e11

// batchWriter writes products in the `namehash batch` / `gpuprod -batch` format into numbered files of about
// batchCap candidates each; jobs collects their jobs.txt lines.
type batchWriter struct {
	dir, stem string
	f         *os.File
	w         *bufio.Writer
	path      string
	cands     float64
	files     int
	products  int
	total     float64
	jobs      []string
}

func enc(s string) string {
	if s == "" {
		return "<empty>"
	}
	return s
}

// product adds one product (parts are concatenated in order); an empty part makes it empty and it is skipped.
func (b *batchWriter) product(parts ...[]string) {
	n := 1.0
	for _, p := range parts {
		n *= float64(len(p))
	}
	if n == 0 {
		return
	}
	if b.f == nil {
		b.path = filepath.Join(b.dir, fmt.Sprintf("%s_%03d.txt", b.stem, b.files))
		f, err := os.Create(b.path)
		if err != nil {
			die("%v", err)
		}
		b.f, b.w, b.cands = f, bufio.NewWriterSize(f, 1<<20), 0
		b.files++
	}
	for _, p := range parts {
		for _, s := range p {
			b.w.WriteString(enc(s))
			b.w.WriteByte('\n')
		}
		b.w.WriteString("\x01\n")
	}
	b.w.WriteString("\x02\n")
	b.cands += n
	b.total += n
	b.products++
	if b.cands >= batchCap {
		b.close()
	}
}

func (b *batchWriter) close() {
	if b.f == nil {
		return
	}
	if err := b.w.Flush(); err != nil {
		die("%s: %v", b.path, err)
	}
	if err := b.f.Close(); err != nil {
		die("%s: %v", b.path, err)
	}
	b.jobs = append(b.jobs, fmt.Sprintf("batch\t%s\t%.0f", b.path, b.cands))
	b.f = nil
}

// runIncr: with gpuParts != "", phases 2, 4 and 7 are written as GPU jobs into gpuParts (see the header) and the
// state goes to gpuParts/state/ for the caller to move into place.
func runIncr(stringsPath, targetsPath, dirsPath, outPath string, workers int, state, gpuParts string) {
	t0 := time.Now()
	base := strings.TrimSuffix(targetsPath, "targets.tsv")
	loadTargets(targetsPath)
	st := func(n string) []string { return readLines(filepath.Join(state, n)) }
	cur := func(n string) []string { return readLines(base + n) }

	// base strings: tokens and folders (tried in full rounds, still needed as the partners of new parts)
	baseTok, baseDirs := baseTokDirs([]string{stringsPath, base + "strings_more.txt"}, state)

	extra, prevExtra := cur("extra_strings.txt"), set(st("extra_strings.txt"))
	newExtra := minus(extra, prevExtra)
	prevTok := map[string]bool{}
	tokensOf(st("extra_strings.txt"), prevTok)
	allTok := map[string]bool{}
	for t := range baseTok {
		allTok[t] = true
	}
	curExtraTok := map[string]bool{}
	tokensOf(extra, curExtraTok)
	newTok := map[string]bool{}
	for t := range curExtraTok {
		allTok[t] = true
		if !baseTok[t] && !prevTok[t] {
			newTok[t] = true
		}
	}
	allDirs := map[string]bool{}
	for d := range baseDirs {
		allDirs[d] = true
	}
	pathDirs(extra, allDirs)
	for _, d := range cur("dirs.txt") {
		if strings.HasPrefix(d, "content/") || strings.HasPrefix(d, "packages/") {
			allDirs[d] = true
		}
	}
	prevDirs := set(st("dirs_all.txt"))
	var dirs, newDirs []string
	for d := range allDirs {
		dirs = append(dirs, d)
		if !prevDirs[d] && !baseDirs[d] {
			newDirs = append(newDirs, d)
		}
	}
	names, newNames := lowerNames(allTok), lowerNames(newTok)
	var toks, newToks []string
	for t := range allTok {
		toks = append(toks, t)
	}
	for t := range newTok {
		newToks = append(newToks, t)
	}
	fmt.Printf("incr: %d new strings, %d new tokens (%d names), %d new dirs of %d\n", len(newExtra), len(newToks), len(newNames), len(newDirs), len(dirs))

	// phase 1: new strings, their variants, prefixes, segments and tokens (CPU in both modes: 32-bit too, small)
	t1 := time.Now()
	parallel(len(newExtra), workers, func(i int, buf []byte) []byte {
		s := newExtra[i]
		for _, v := range []string{s, strings.ToLower(s), strings.Trim(s, "./: "), ext.ReplaceAllString(s, "")} {
			if v != "" {
				test([]byte(v), 1, true)
			}
		}
		if strings.Contains(s, "/") {
			parts := strings.Split(strings.Trim(s, "/"), "/")
			for j := 1; j < len(parts); j++ {
				test([]byte(strings.Join(parts[:j], "/")), 1, true)
			}
			for _, seg := range parts {
				test([]byte(seg), 1, true)
			}
		}
		return buf
	})
	parallel(len(newToks), workers, func(i int, buf []byte) []byte {
		test([]byte(newToks[i]), 1, true)
		test([]byte(strings.ToLower(newToks[i])), 1, true)
		return buf
	})
	fmt.Printf("phase 1 %v (hashing %v), %d hits\n", time.Since(t0).Round(time.Second), time.Since(t1).Round(time.Millisecond), len(hits))

	// phase 2: new folders x all names, all folders x new names (d/n, d/n/n)
	dn := func(d string, ns []string, buf []byte) []byte {
		for _, n := range ns {
			buf = append(append(append(buf[:0], d...), '/'), n...)
			test(buf, 2, false)
			buf = append(append(buf, '/'), n...)
			test(buf, 2, false)
		}
		return buf
	}
	p := func(n string) string { return filepath.Join(gpuParts, n) }
	slash := func(s string) string { return s + "/" }
	var jobs []string
	if gpuParts != "" {
		os.MkdirAll(gpuParts, 0o755)
		twice := func(s string) string { return s + "/" + s }
		if len(newDirs) > 0 && len(names) > 0 {
			writeLines(p("p2_newdirs.txt"), newDirs, slash)
			writeLines(p("p2_names.txt"), names, nil)
			writeLines(p("p2_names2.txt"), names, twice)
			jobs = append(jobs, p("p2_newdirs.txt")+"\t"+p("p2_names.txt"), p("p2_newdirs.txt")+"\t"+p("p2_names2.txt"))
		}
		if len(newNames) > 0 && len(dirs) > 0 {
			writeLines(p("p2_dirs.txt"), dirs, slash)
			writeLines(p("p2_newnames.txt"), newNames, nil)
			writeLines(p("p2_newnames2.txt"), newNames, twice)
			jobs = append(jobs, p("p2_dirs.txt")+"\t"+p("p2_newnames.txt"), p("p2_dirs.txt")+"\t"+p("p2_newnames2.txt"))
		}
		fmt.Printf("phase 2 -> %d GPU jobs in %s (%d new dirs x %d names, %d dirs x %d new names)\n", len(jobs), gpuParts, len(newDirs), len(names), len(dirs), len(newNames))
	} else {
		parallel(len(newDirs), workers, func(i int, buf []byte) []byte { return dn(newDirs[i], names, buf) })
		if len(newNames) > 0 {
			parallel(len(dirs), workers, func(i int, buf []byte) []byte { return dn(dirs[i], newNames, buf) })
		}
		fmt.Printf("phase 2 (%d new dirs x %d names, %d dirs x %d new names) %v, %d hits\n", len(newDirs), len(names), len(dirs), len(newNames), time.Since(t0).Round(time.Second), len(hits))
	}

	// phase 4: layer prefixes
	pre, prevPre := cur("prefixes.txt"), set(st("prefixes.txt"))
	newPre := minus(pre, prevPre)
	lt := func(p string, ts []string, buf []byte) []byte {
		for _, t := range ts {
			buf = append(append(append(buf[:0], p...), '/'), t...)
			test(buf, 4, false)
		}
		return buf
	}
	if gpuParts != "" {
		// new prefixes x all tokens + all prefixes x new tokens, as products of part files
		n4 := len(jobs)
		if len(newPre) > 0 && len(toks) > 0 {
			writeLines(p("p4_newpre.txt"), newPre, slash)
			writeLines(p("p4_toks.txt"), toks, nil)
			jobs = append(jobs, p("p4_newpre.txt")+"\t"+p("p4_toks.txt"))
		}
		if len(newToks) > 0 && len(pre) > 0 {
			writeLines(p("p4_pre.txt"), pre, slash)
			writeLines(p("p4_newtoks.txt"), newToks, nil)
			jobs = append(jobs, p("p4_pre.txt")+"\t"+p("p4_newtoks.txt"))
		}
		fmt.Printf("phase 4 -> %d GPU jobs (%d new prefixes x %d tokens, %d prefixes x %d new tokens)\n", len(jobs)-n4, len(newPre), len(toks), len(pre), len(newToks))
	} else {
		parallel(len(newPre), workers, func(i int, buf []byte) []byte { return lt(newPre[i], toks, buf) })
		if len(newToks) > 0 {
			parallel(len(pre), workers, func(i int, buf []byte) []byte { return lt(pre[i], newToks, buf) })
		}
	}

	// phase 6: new zone words with affixes (CPU in both modes: it tests 32-bit thin hashes too, and it is small,
	// zone_words.txt x 3198 candidates at most)
	t6 := time.Now()
	zw := minus(cur("zone_words.txt"), set(st("zone_words.txt")))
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
		return buf
	})
	fmt.Printf("phase 6 (%d new zone words, CPU) %v\n", len(zw), time.Since(t6).Round(time.Millisecond))

	// phase 7: per archive, combinations with a new folder, a new base or a new suffix
	sufs := append([]string{""}, cur("suffixes.txt")...)
	prevSuf := set(st("suffixes.txt"))
	prevSuf[""] = true
	newSufs := minus(sufs, prevSuf)
	groups, prevGroups := parseGroups(cur("archive_groups.txt")), parseGroups(st("archive_groups.txt"))
	var ids []string
	for id := range groups {
		ids = append(ids, id)
	}
	subs := []string{"", "/textures", "/textures_packed", "/texture_packed", "/materials", "/material", "/animation", "/animations"}
	if gpuParts != "" {
		// Per group, the pairs (folder, base) split exactly as below: a new folder (all bases, all suffixes), an
		// old folder with a new base (all suffixes), both old (new suffixes only). Each is one product
		// [folder+sub+"/"] x [base, "m_"+base] x [suffix], written into batch files.
		sort.Strings(ids)
		bw := &batchWriter{dir: gpuParts, stem: "p7_batch"}
		fold := func(ds []string) []string {
			var out []string
			for _, d := range ds {
				for _, sub := range subs {
					out = append(out, d+sub+"/")
				}
			}
			return out
		}
		mbase := func(bs []string) []string {
			var out []string
			for _, b := range bs {
				out = append(out, b, "m_"+b)
			}
			return out
		}
		for _, id := range ids {
			g, pg := groups[id], prevGroups[id]
			pd, pb := set(pg[0]), set(pg[1])
			var newD, oldD, newB, oldB []string
			for _, d := range g[0] {
				if pd[d] {
					oldD = append(oldD, d)
				} else {
					newD = append(newD, d)
				}
			}
			for _, b := range g[1] {
				if pb[b] {
					oldB = append(oldB, b)
				} else {
					newB = append(newB, b)
				}
			}
			bw.product(fold(newD), mbase(g[1]), sufs)
			bw.product(fold(oldD), mbase(newB), sufs)
			bw.product(fold(oldD), mbase(oldB), newSufs)
		}
		bw.close()
		jobs = append(jobs, bw.jobs...)
		fmt.Printf("phase 7 -> %d GPU batch jobs (%d groups, %d products, %.3gG candidates, %d new suffixes)\n", len(bw.jobs), len(ids), bw.products, bw.total/1e9, len(newSufs))
		writeLines(p("jobs.txt"), jobs, nil)
		fmt.Printf("phases 4/6/7 %v, %d hits, %d GPU jobs in %s\n", time.Since(t0).Round(time.Second), len(hits), len(jobs), gpuParts)
	} else {
		runPhase7(ids, groups, prevGroups, subs, sufs, newSufs, workers)
		fmt.Printf("phases 4/6/7 %v, %d hits\n", time.Since(t0).Round(time.Second), len(hits))
	}

	writeHits(outPath)
	// the current inputs are now tried; with gpuParts the caller moves gpuParts/state into place once it has recorded
	// the GPU jobs (a state that cannot be saved is reported and makes the exit status 1; the hits above are written)
	if gpuParts != "" {
		state = filepath.Join(gpuParts, "state")
	}
	saveIncrState(base, state, dirs)
	fmt.Printf("incr done %v, %d hits\n", time.Since(t0).Round(time.Second), len(hits))
}

func runPhase7(ids []string, groups, prevGroups map[string][2][]string, subs, sufs, newSufs []string, workers int) {
	parallel(len(ids), workers, func(i int, buf []byte) []byte {
		g, pg := groups[ids[i]], prevGroups[ids[i]]
		pd, pb := set(pg[0]), set(pg[1])
		for _, d := range g[0] {
			for _, b := range g[1] {
				ss := newSufs
				if !pd[d] || !pb[b] {
					ss = sufs
				}
				if len(ss) == 0 {
					continue
				}
				for _, sub := range subs {
					for _, p := range []string{"", "m_"} {
						for _, s := range ss {
							buf = append(append(append(append(append(append(buf[:0], d...), sub...), '/'), p...), b...), s...)
							test(buf, 7, false)
						}
					}
				}
			}
		}
		return buf
	})
}

// saveIncrState writes the round's inputs as the new state (the next round's "previous").
func saveIncrState(base, state string, dirs []string) {
	var saveErrs []error
	if err := os.MkdirAll(state, 0o755); err != nil {
		saveErrs = append(saveErrs, err)
	}
	for _, n := range []string{"extra_strings.txt", "prefixes.txt", "zone_words.txt", "archive_groups.txt", "suffixes.txt"} {
		if err := copyFile(base+n, filepath.Join(state, n)); err != nil {
			saveErrs = append(saveErrs, err)
		}
	}
	if f, err := os.Create(filepath.Join(state, "dirs_all.txt")); err != nil {
		saveErrs = append(saveErrs, err)
	} else {
		w := bufio.NewWriter(f)
		for _, d := range dirs {
			w.WriteString(d + "\n")
		}
		if err := w.Flush(); err != nil {
			saveErrs = append(saveErrs, err)
		}
		if err := f.Close(); err != nil {
			saveErrs = append(saveErrs, err)
		}
	}
	if len(saveErrs) > 0 {
		for _, err := range saveErrs {
			fmt.Fprintln(os.Stderr, "namehash: cannot save the state:", err)
		}
		die("the state in %s is incomplete: the next -incr round may try candidates again", state)
	}
}
