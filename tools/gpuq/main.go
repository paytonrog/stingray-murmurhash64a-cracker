// gpuq: a tiny shared FIFO queue for GPU jobs (Windows).
//
//	gpuq [-priority] [-max-min N] <command...>   wait for our turn, run the command, release
//	                    (time limit N minutes, default 30 or GPUQ_MAX_MIN; 0 = none; on expiry the
//	                    child's process tree is killed and gpuq exits 124; -priority: go ahead of all
//	                    normal waiters, e.g. a driver of many short jobs such as loop/gpuloop.py; the
//	                    running job is not interrupted)
//	gpuq status         show the running job and the queue
//
// The command's output and exit code are passed through. Other exit codes of gpuq itself: 2 usage,
// 124 time limit, 127 the command could not be started, 130 interrupted while waiting.
//
// State lives in the queue dir (default: the folder holding gpuq.exe; override with GPUQ_DIR):
//
//	gpu.lock/            the GPU lock. Taken with an atomic mkdir, so a plain shell loop
//	                     `until mkdir gpu.lock; do sleep 3; done; ...; rmdir gpu.lock` shares it safely
//	                     (such users do not take part in the queue order).
//	gpu.lock/owner       written by gpuq: gpuq PID + start time, child PID + start time, command.
//	gpuq.d/<ticket>      one file per waiting/running gpuq job; ticket name = arrival time + PID,
//	                     so sorting the names gives FIFO order.
//
// Stale recovery: a ticket or lock whose recorded processes are all gone (PID dead, or PID reused
// by a process with a different start time) is removed by whoever notices. A gpu.lock without an
// owner file (a plain mkdir user) is only reclaimed after GPUQ_FOREIGN_STALE (default 20m), unless it
// holds only an owner.tmp<pid> file of a gpuq that is gone: that one is reclaimed at once.
//
// Environment:
//
//	GPUQ_DIR=<dir>             queue folder (default: the folder holding gpuq.exe)
//	GPUQ_MAX_MIN=<minutes>     default time limit when -max-min is not given (default 30; 0 = none; a value
//	                           that is not a number is a usage error)
//	GPUQ_FOREIGN_STALE=<dur>   age after which an ownerless gpu.lock is reclaimed, as a positive Go duration
//	                           such as 30m (default 20m; any other value is a usage error)
package main

import (
	"bufio"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync/atomic"
	"syscall"
	"time"
	"unsafe"
)

const stillActive = 259

var (
	qdir      string
	lockDir   string
	ownerFile string
	ticketDir string
	poll      = time.Second
	// foreignStale: age after which an ownerless gpu.lock is reclaimed (GPUQ_FOREIGN_STALE)
	foreignStale = 20 * time.Minute
)

// procStart returns the creation time (FILETIME as int64) of a live process, or 0 if it is gone.
func procStart(pid int) int64 {
	if pid <= 0 {
		return 0
	}
	const access = 0x1000 // PROCESS_QUERY_LIMITED_INFORMATION
	h, err := syscall.OpenProcess(access, false, uint32(pid))
	if err != nil {
		if errors.Is(err, syscall.ERROR_ACCESS_DENIED) {
			return -1 // exists, can't inspect: treat as alive
		}
		return 0
	}
	defer syscall.CloseHandle(h)
	var code uint32
	if syscall.GetExitCodeProcess(h, &code) == nil && code != stillActive {
		return 0
	}
	var c, e, k, u syscall.Filetime
	if syscall.GetProcessTimes(h, &c, &e, &k, &u) != nil {
		return -1
	}
	return c.Nanoseconds()
}

var (
	kernel32                    = syscall.NewLazyDLL("kernel32.dll")
	procCreateJobObject         = kernel32.NewProc("CreateJobObjectW")
	procSetInformationJobObject = kernel32.NewProc("SetInformationJobObject")
	procAssignProcessToJob      = kernel32.NewProc("AssignProcessToJobObject")
	procTerminateJobObject      = kernel32.NewProc("TerminateJobObject")
)

type jobBasicLimit struct {
	PerProcessUserTimeLimit int64
	PerJobUserTimeLimit     int64
	LimitFlags              uint32
	MinimumWorkingSetSize   uintptr
	MaximumWorkingSetSize   uintptr
	ActiveProcessLimit      uint32
	Affinity                uintptr
	PriorityClass           uint32
	SchedulingClass         uint32
}

type jobExtendedLimit struct {
	Basic                 jobBasicLimit
	IoInfo                [6]uint64
	ProcessMemoryLimit    uintptr
	JobMemoryLimit        uintptr
	PeakProcessMemoryUsed uintptr
	PeakJobMemoryUsed     uintptr
}

// newKillJob creates a job object (kill-on-close: if gpuq dies, the whole job dies with it, so the
// GPU is freed too) and assigns pid to it. Returns 0 on failure (then only taskkill is used).
func newKillJob(pid int) syscall.Handle {
	j, _, _ := procCreateJobObject.Call(0, 0)
	if j == 0 {
		return 0
	}
	var info jobExtendedLimit
	info.Basic.LimitFlags = 0x2000 // JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
	procSetInformationJobObject.Call(j, 9, uintptr(unsafe.Pointer(&info)), unsafe.Sizeof(info))
	h, err := syscall.OpenProcess(0x0101, false, uint32(pid)) // PROCESS_SET_QUOTA|PROCESS_TERMINATE
	if err != nil {
		syscall.CloseHandle(syscall.Handle(j))
		return 0
	}
	defer syscall.CloseHandle(h)
	if r, _, _ := procAssignProcessToJob.Call(j, uintptr(h)); r == 0 {
		syscall.CloseHandle(syscall.Handle(j))
		return 0
	}
	return syscall.Handle(j) // deliberately never closed: closing it kills the job
}

// alive: the process (pid, start) still exists. start==0 means "unknown start time".
func alive(pid int, start int64) bool {
	s := procStart(pid)
	if s == 0 {
		return false
	}
	return s == -1 || start == 0 || s == start
}

type record map[string]string

func readRecord(path string) (record, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()
	r := record{}
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		if k, v, ok := strings.Cut(sc.Text(), "="); ok {
			r[k] = v
		}
	}
	return r, nil
}

func (r record) int(k string) int64 { n, _ := strconv.ParseInt(r[k], 10, 64); return n }

// recordAlive: any process named in the record (pid/start, child/childstart) still exists.
func recordAlive(r record) bool {
	if alive(int(r.int("pid")), r.int("start")) {
		return true
	}
	if c := int(r.int("child")); c > 0 && alive(c, r.int("childstart")) {
		return true
	}
	return false
}

func writeFileAtomic(path, content string) error {
	tmp := path + ".tmp" + strconv.Itoa(os.Getpid())
	if err := os.WriteFile(tmp, []byte(content), 0o644); err != nil {
		return err
	}
	// On Windows the rename fails while another gpuq has the target open for reading (every waiter
	// and every `gpuq status` reads gpu.lock/owner). Retry, and never leave the tmp file behind: a
	// leftover file in gpu.lock makes the directory impossible to remove, which leaks the lock.
	var err error
	for i := 0; i < 20; i++ {
		if err = os.Rename(tmp, path); err == nil {
			return nil
		}
		time.Sleep(25 * time.Millisecond)
	}
	os.Remove(tmp)
	return err
}

// removeLock deletes gpu.lock with everything gpuq may have left in it (owner and owner.tmp<pid>).
// It retries for up to ~2 s: while another gpuq has owner open for reading, the delete is only
// pending and the rmdir fails with "directory not empty"; giving up there would leave an empty ownerless
// gpu.lock that every waiter treats as a foreign lock until GPUQ_FOREIGN_STALE. Nobody else can take the lock
// while the directory exists (mkdir fails), so retrying cannot remove another holder's lock.
func removeLock() {
	for i := 0; i < 80; i++ {
		os.Remove(ownerFile)
		if tmps, _ := filepath.Glob(ownerFile + ".tmp*"); tmps != nil {
			for _, t := range tmps {
				os.Remove(t)
			}
		}
		if err := os.Remove(lockDir); err == nil || os.IsNotExist(err) {
			return
		}
		time.Sleep(25 * time.Millisecond)
	}
	fmt.Fprintln(os.Stderr, "gpuq: could not remove gpu.lock; waiters will reclaim it")
}

// deadOwnerTmp: gpu.lock has no owner file but holds an owner.tmp<pid> written by a gpuq that is gone
// (its rename failed and it exited), so the lock is ours to take at once.
func deadOwnerTmp() bool {
	tmps, _ := filepath.Glob(ownerFile + ".tmp*")
	for _, t := range tmps {
		if r, err := readRecord(t); err == nil && r["pid"] != "" && !recordAlive(r) {
			return true
		}
	}
	return false
}

type ticket struct {
	name string
	rec  record
}

// tickets returns live tickets in FIFO order, deleting dead ones.
func tickets() []ticket {
	ents, _ := os.ReadDir(ticketDir)
	var out []ticket
	for _, e := range ents {
		n := e.Name()
		if strings.Contains(n, ".tmp") {
			continue
		}
		p := filepath.Join(ticketDir, n)
		r, err := readRecord(p)
		if err != nil {
			continue
		}
		if !recordAlive(r) {
			os.Remove(p)
			continue
		}
		out = append(out, ticket{n, r})
	}
	sort.Slice(out, func(i, j int) bool { return out[i].name < out[j].name })
	return out
}

// reclaimStaleLock removes gpu.lock if its holder is gone. Returns a description of the holder.
func reclaimStaleLock() (holder string) {
	st, err := os.Stat(lockDir)
	if err != nil {
		return ""
	}
	r, err := readRecord(ownerFile)
	if err != nil {
		// No owner file: a plain `mkdir gpu.lock` user, or a gpuq that is just writing it.
		age := time.Since(st.ModTime())
		limit := foreignStale
		if deadOwnerTmp() {
			fmt.Fprintf(os.Stderr, "gpuq: reclaiming gpu.lock left by a dead gpuq (owner.tmp only)\n")
			removeLock()
			return ""
		}
		if age > limit {
			fmt.Fprintf(os.Stderr, "gpuq: reclaiming ownerless gpu.lock (age %s)\n", age.Round(time.Second))
			removeLock()
			return ""
		}
		return fmt.Sprintf("external mkdir lock (age %s)", age.Round(time.Second))
	}
	if !recordAlive(r) {
		fmt.Fprintf(os.Stderr, "gpuq: reclaiming stale gpu.lock of dead pid %s (%s)\n", r["pid"], r["cmd"])
		removeLock()
		return ""
	}
	return fmt.Sprintf("pid %s since %s: %s", r["pid"], r["since"], r["cmd"])
}

func status() {
	h := reclaimStaleLock()
	if h == "" {
		h = "(none)"
	}
	fmt.Println("running:", h)
	ts := tickets()
	n := 0
	for _, t := range ts {
		if t.rec["state"] == "running" {
			continue
		}
		n++
		fmt.Printf("  %d. pid %s since %s: %s\n", n, t.rec["pid"], t.rec["since"], t.rec["cmd"])
	}
	if n == 0 {
		fmt.Println("queue: empty")
	}
}

func main() {
	qdir = os.Getenv("GPUQ_DIR")
	if qdir == "" {
		exe, _ := os.Executable()
		qdir = filepath.Dir(exe)
	}
	lockDir = filepath.Join(qdir, "gpu.lock")
	ownerFile = filepath.Join(lockDir, "owner")
	ticketDir = filepath.Join(qdir, "gpuq.d")
	os.MkdirAll(ticketDir, 0o755)

	args := os.Args[1:]
	if len(args) == 0 || args[0] == "-h" || args[0] == "--help" {
		fmt.Fprintln(os.Stderr, "usage: gpuq [-priority] [-max-min N] <command...> | gpuq status   (queue dir:", qdir+")")
		os.Exit(2)
	}
	if s := os.Getenv("GPUQ_FOREIGN_STALE"); s != "" {
		v, err := time.ParseDuration(s)
		if err != nil || v <= 0 {
			fmt.Fprintln(os.Stderr, "gpuq: bad GPUQ_FOREIGN_STALE value (want a positive Go duration such as 30m):", s)
			os.Exit(2)
		}
		foreignStale = v
	}
	if len(args) == 1 && args[0] == "status" {
		status()
		return
	}
	maxMin := 30.0
	if s := os.Getenv("GPUQ_MAX_MIN"); s != "" {
		v, err := strconv.ParseFloat(s, 64)
		if err != nil {
			fmt.Fprintln(os.Stderr, "gpuq: bad GPUQ_MAX_MIN value:", s)
			os.Exit(2)
		}
		maxMin = v
	}
	priority := false
	for len(args) > 0 {
		switch args[0] {
		case "-max-min", "--max-min":
			if len(args) < 3 {
				fmt.Fprintln(os.Stderr, "usage: gpuq [-priority] [-max-min N] <command...>")
				os.Exit(2)
			}
			v, err := strconv.ParseFloat(args[1], 64)
			if err != nil {
				fmt.Fprintln(os.Stderr, "gpuq: bad -max-min value:", args[1])
				os.Exit(2)
			}
			maxMin, args = v, args[2:]
			continue
		case "-priority", "--priority":
			priority, args = true, args[1:]
			continue
		}
		break
	}
	if len(args) == 0 {
		fmt.Fprintln(os.Stderr, "usage: gpuq [-priority] [-max-min N] <command...>")
		os.Exit(2)
	}
	os.Exit(run(args, time.Duration(maxMin*float64(time.Minute)), priority))
}

// run queues and runs one job. A priority ticket's name starts with '!', which sorts before the normal
// (digit-first) names, so it goes ahead of every normal waiter (FIFO among priority tickets); the running job is
// never interrupted.
func run(args []string, limit time.Duration, priority bool) int {
	pid := os.Getpid()
	start := procStart(pid)
	cmdline := strings.Join(args, " ")
	since := time.Now().Format("15:04:05")
	base := fmt.Sprintf("pid=%d\nstart=%d\nsince=%s\ncmd=%s\n", pid, start, since, cmdline)

	tname := fmt.Sprintf("%020d-%08d", time.Now().UnixNano(), pid)
	if priority {
		tname = "!" + tname
	}
	tpath := filepath.Join(ticketDir, tname)
	if err := writeFileAtomic(tpath, base+"state=waiting\n"); err != nil {
		fmt.Fprintln(os.Stderr, "gpuq: cannot write ticket:", err)
		return 1
	}
	haveLock := false
	cleanup := func() {
		if haveLock {
			removeLock()
			haveLock = false
		}
		os.Remove(tpath)
	}
	defer cleanup()

	// Ctrl+C / close: the console delivers it to the child too; we just clean up.
	sig := make(chan os.Signal, 1)
	signal.Notify(sig, os.Interrupt, syscall.SIGTERM)
	var child *exec.Cmd
	go func() {
		<-sig
		if child == nil || child.Process == nil {
			cleanup()
			os.Exit(130)
		}
	}()

	// Wait for our turn: first live ticket AND we win the mkdir.
	lastPos := -1
	for {
		ts := tickets()
		pos := 0
		for i, t := range ts {
			if t.name == tname {
				pos = i
				break
			}
		}
		if pos == 0 {
			holder := reclaimStaleLock()
			if err := os.Mkdir(lockDir, 0o755); err == nil {
				haveLock = true
				break
			}
			if lastPos != 0 {
				if holder == "" {
					holder = reclaimStaleLock()
				}
				fmt.Fprintf(os.Stderr, "gpuq: next in line; GPU held by %s\n", holder)
			}
		} else if pos != lastPos {
			fmt.Fprintf(os.Stderr, "gpuq: waiting, position %d in queue (%d ahead)\n", pos, pos)
		}
		lastPos = pos
		time.Sleep(poll)
	}

	writeFileAtomic(ownerFile, base)
	fmt.Fprintf(os.Stderr, "gpuq: running: %s\n", cmdline)

	child = exec.Command(args[0], args[1:]...)
	if errors.Is(child.Err, exec.ErrDot) {
		child.Err = nil
	}
	child.Stdin, child.Stdout, child.Stderr = os.Stdin, os.Stdout, os.Stderr
	if err := child.Start(); err != nil {
		fmt.Fprintln(os.Stderr, "gpuq:", err)
		return 127
	}
	cpid := child.Process.Pid
	extra := fmt.Sprintf("child=%d\nchildstart=%d\n", cpid, procStart(cpid))
	writeFileAtomic(ownerFile, base+extra)
	writeFileAtomic(tpath, base+extra+"state=running\n")

	// Put the child in a job object: its descendants inherit membership even when the parent-PID
	// chain is broken (Git Bash/MSYS fork does that, so `taskkill /T` alone misses grandchildren).
	job := newKillJob(cpid)

	var timedOut atomic.Bool
	if limit > 0 {
		t := time.AfterFunc(limit, func() {
			timedOut.Store(true)
			fmt.Fprintf(os.Stderr, "\ngpuq: TIME LIMIT: job exceeded %s, killing process tree of pid %d: %s\n",
				limit, cpid, cmdline)
			if job != 0 {
				procTerminateJobObject.Call(uintptr(job), 124)
			}
			exec.Command("taskkill", "/PID", strconv.Itoa(cpid), "/T", "/F").Run()
			child.Process.Kill()
		})
		defer t.Stop()
	}

	err := child.Wait()
	if timedOut.Load() {
		fmt.Fprintln(os.Stderr, "gpuq: job killed (time limit); lock released, exit 124")
		return 124
	}
	code := 0
	if err != nil {
		var ee *exec.ExitError
		if errors.As(err, &ee) {
			code = ee.ExitCode()
		} else {
			fmt.Fprintln(os.Stderr, "gpuq:", err)
			code = 1
		}
	}
	return code
}
