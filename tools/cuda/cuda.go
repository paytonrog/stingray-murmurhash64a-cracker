// Package cuda is a small wrapper over the CUDA driver API (nvcuda.dll, installed with the NVIDIA driver), in pure Go:
// no cgo, no CUDA toolkit and no C compiler are needed to build or run the tools.
//
// Kernels are CUDA C++ sources (<tool>/kernel.cu) compiled ahead of time to PTX (<tool>/kernel.ptx, committed; rebuild
// with `python tools/cuda/mkptx.py`). A tool embeds its PTX and loads it with Module; the driver compiles it for the
// GPU it finds.
//
//	c, err := cuda.Open()
//	mod, err := c.Module(ptx)
//	k, err := mod.Kernel("kmain")
//	buf, err := cuda.NewBuffer(c, items, true)          // device copy of a Go slice; buf.Items is the host side
//	err = k.Launch(global, local, 0, buf, uint32(n))    // one thread per item of `global`, in blocks of `local`
//	err = c.Sync()
//	err = buf.Read()                                    // device -> buf.Items
//
// Kernel arguments: a *Buffer passes its device pointer; integers are passed by value with their Go size, so they
// must match the kernel's parameter types (uint32 for uint, uint64 for ulong, uint8 for uchar).
package cuda

import (
	"fmt"
	"os"
	"runtime"
	"syscall"
	"unsafe"
)

var (
	dll                = syscall.NewLazyDLL("nvcuda.dll")
	pInit              = dll.NewProc("cuInit")
	pDeviceGetCount    = dll.NewProc("cuDeviceGetCount")
	pDeviceGet         = dll.NewProc("cuDeviceGet")
	pDeviceGetName     = dll.NewProc("cuDeviceGetName")
	pDeviceTotalMem    = dll.NewProc("cuDeviceTotalMem_v2")
	pCtxCreate         = dll.NewProc("cuCtxCreate_v2")
	pCtxDestroy        = dll.NewProc("cuCtxDestroy_v2")
	pCtxSetCurrent     = dll.NewProc("cuCtxSetCurrent")
	pCtxSynchronize    = dll.NewProc("cuCtxSynchronize")
	pModuleLoadDataEx  = dll.NewProc("cuModuleLoadDataEx")
	pModuleGetFunction = dll.NewProc("cuModuleGetFunction")
	pMemAlloc          = dll.NewProc("cuMemAlloc_v2")
	pMemFree           = dll.NewProc("cuMemFree_v2")
	pMemcpyHtoD        = dll.NewProc("cuMemcpyHtoD_v2")
	pMemcpyDtoH        = dll.NewProc("cuMemcpyDtoH_v2")
	pMemsetD8          = dll.NewProc("cuMemsetD8_v2")
	pLaunchKernel      = dll.NewProc("cuLaunchKernel")
	pGetErrorName      = dll.NewProc("cuGetErrorName")
)

// Ctx is one CUDA context on one GPU.
type Ctx struct {
	h    uintptr
	Name string // the GPU's name
	Mem  uint64 // its memory in bytes
}

// cstr copies a NUL-terminated C string owned by the driver. p comes straight from the driver as a *byte (never
// through a uintptr), so no uintptr -> unsafe.Pointer conversion is needed.
func cstr(p *byte) string {
	if p == nil {
		return ""
	}
	n := 0
	for *(*byte)(unsafe.Add(unsafe.Pointer(p), n)) != 0 {
		n++
	}
	return string(unsafe.Slice(p, n))
}

func check(what string, r uintptr) error {
	if r == 0 {
		return nil
	}
	var name *byte
	pGetErrorName.Call(r, uintptr(unsafe.Pointer(&name)))
	return fmt.Errorf("%s: CUDA error %d (%s)", what, r, cstr(name))
}

// Open creates a context on GPU number dev (0 = the first NVIDIA GPU).
func Open(dev ...int) (*Ctx, error) {
	if err := dll.Load(); err != nil {
		return nil, fmt.Errorf("no CUDA driver (nvcuda.dll not found: an NVIDIA GPU and its driver are needed): %w", err)
	}
	if r, _, _ := pInit.Call(0); r != 0 {
		return nil, check("cuInit", r)
	}
	var n int32
	if r, _, _ := pDeviceGetCount.Call(uintptr(unsafe.Pointer(&n))); r != 0 || n == 0 {
		return nil, fmt.Errorf("no CUDA GPU found")
	}
	want := 0
	if len(dev) > 0 {
		want = dev[0]
	}
	if want < 0 || want >= int(n) {
		return nil, fmt.Errorf("GPU %d not found (%d CUDA GPUs)", want, n)
	}
	var d int32
	if r, _, _ := pDeviceGet.Call(uintptr(unsafe.Pointer(&d)), uintptr(want)); r != 0 {
		return nil, check("cuDeviceGet", r)
	}
	c := &Ctx{}
	name := make([]byte, 128)
	pDeviceGetName.Call(uintptr(unsafe.Pointer(&name[0])), uintptr(len(name)), uintptr(d))
	for i, b := range name {
		if b == 0 {
			c.Name = string(name[:i])
			break
		}
	}
	pDeviceTotalMem.Call(uintptr(unsafe.Pointer(&c.Mem)), uintptr(d))
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()
	// How the host thread waits for the GPU (Ctx.Sync and every buffer read). CUDA_SCHED=auto (default: spin when
	// there are spare CPU cores, else yield) | spin (lowest latency, one core at 100%) | yield | block (sleep until
	// the GPU is done: least CPU, ~0.1 ms more latency per wait).
	flags := map[string]uintptr{"": 0, "auto": 0, "spin": 1, "yield": 2, "block": 4}[os.Getenv("CUDA_SCHED")]
	if r, _, _ := pCtxCreate.Call(uintptr(unsafe.Pointer(&c.h)), flags, uintptr(d)); r != 0 {
		return nil, check("cuCtxCreate", r)
	}
	return c, nil
}

// use makes the context current on this OS thread for one driver call; the caller must call the returned func.
func (c *Ctx) use() func() {
	runtime.LockOSThread()
	pCtxSetCurrent.Call(c.h)
	return runtime.UnlockOSThread
}

// Sync waits for every launched kernel to finish.
func (c *Ctx) Sync() error {
	defer c.use()()
	r, _, _ := pCtxSynchronize.Call()
	return check("cuCtxSynchronize", r)
}

// Close destroys the context and everything allocated in it.
func (c *Ctx) Close() {
	if c.h != 0 {
		pCtxDestroy.Call(c.h)
		c.h = 0
	}
}

// Module is a loaded PTX image.
type Module struct {
	c *Ctx
	h uintptr
}

// Module loads a PTX image (text). On a compile error the driver's log is part of the error.
func (c *Ctx) Module(ptx []byte) (*Module, error) {
	defer c.use()()
	img := append(append([]byte(nil), ptx...), 0)
	log := make([]byte, 16384)
	opts := []uint32{5, 6} // CU_JIT_ERROR_LOG_BUFFER, CU_JIT_ERROR_LOG_BUFFER_SIZE_BYTES
	vals := []uintptr{uintptr(unsafe.Pointer(&log[0])), uintptr(len(log))}
	m := &Module{c: c}
	r, _, _ := pModuleLoadDataEx.Call(uintptr(unsafe.Pointer(&m.h)), uintptr(unsafe.Pointer(&img[0])), 2,
		uintptr(unsafe.Pointer(&opts[0])), uintptr(unsafe.Pointer(&vals[0])))
	runtime.KeepAlive(img)
	if r != 0 {
		n := 0
		for n < len(log) && log[n] != 0 {
			n++
		}
		return nil, fmt.Errorf("%v\n%s", check("cuModuleLoadDataEx", r), log[:n])
	}
	return m, nil
}

// Kernel is one entry point of a module.
type Kernel struct {
	c    *Ctx
	h    uintptr
	name string
}

// Kernel finds an `extern "C" __global__` function by name.
func (m *Module) Kernel(name string) (*Kernel, error) {
	defer m.c.use()()
	k := &Kernel{c: m.c, name: name}
	b := append([]byte(name), 0)
	r, _, _ := pModuleGetFunction.Call(uintptr(unsafe.Pointer(&k.h)), m.h, uintptr(unsafe.Pointer(&b[0])))
	runtime.KeepAlive(b)
	return k, check("kernel "+name, r)
}

type devPtr interface{ devPtr() uint64 }

// Launch starts the kernel with one thread per index 0..global-1, in blocks of `local` threads (at most 1024; global
// is rounded up to whole blocks, so a kernel must ignore indexes past its real count). shared = bytes of dynamic
// shared memory per block (`extern __shared__` in the kernel), 0 if it uses none. It returns once the launch is
// queued: call Ctx.Sync, or read a buffer, to wait for the result.
func (k *Kernel) Launch(global, local uint64, shared int, args ...any) error {
	if local == 0 {
		local = 256
	}
	if local > 1024 {
		return fmt.Errorf("%s: block size %d is over CUDA's limit of 1024", k.name, local)
	}
	grid := (global + local - 1) / local
	if grid == 0 {
		return nil
	}
	if grid > 0x7fffffff {
		return fmt.Errorf("%s: %d blocks is over CUDA's limit; launch fewer threads at once", k.name, grid)
	}
	vals := make([]uint64, len(args))
	ptrs := make([]unsafe.Pointer, len(args))
	for i, a := range args {
		switch v := a.(type) {
		case devPtr:
			vals[i] = v.devPtr()
		case uint64:
			vals[i] = v
		case int64:
			vals[i] = uint64(v)
		case uint32:
			vals[i] = uint64(v)
		case int32:
			vals[i] = uint64(uint32(v))
		case uint16:
			vals[i] = uint64(v)
		case uint8:
			vals[i] = uint64(v)
		default:
			return fmt.Errorf("%s: argument %d has type %T; pass a *Buffer or a sized integer", k.name, i, a)
		}
		ptrs[i] = unsafe.Pointer(&vals[i])
	}
	var pp uintptr
	if len(ptrs) > 0 {
		pp = uintptr(unsafe.Pointer(&ptrs[0]))
	}
	defer k.c.use()()
	r, _, _ := pLaunchKernel.Call(k.h, uintptr(grid), 1, 1, uintptr(local), 1, 1, uintptr(shared), 0, pp, 0)
	runtime.KeepAlive(vals)
	runtime.KeepAlive(ptrs)
	return check("launch "+k.name, r)
}

// Buffer is device memory with a host-side slice. Items is the host copy: Write sends it to the GPU, Read fetches
// it back. Both wait for running kernels first.
type Buffer[T any] struct {
	Items []T
	c     *Ctx
	ptr   uint64
	size  uintptr // bytes allocated on the device
}

func (b *Buffer[T]) devPtr() uint64 { return b.ptr }

func elemSize[T any]() uintptr {
	var z T
	return unsafe.Sizeof(z)
}

// NewBuffer allocates device memory for items (at least one element) and, if upload is set, copies them to it.
func NewBuffer[T any](c *Ctx, items []T, upload bool) (*Buffer[T], error) {
	b := &Buffer[T]{Items: items, c: c}
	b.size = uintptr(len(items)) * elemSize[T]()
	if b.size == 0 {
		b.size = 8
	}
	done := c.use()
	r, _, _ := pMemAlloc.Call(uintptr(unsafe.Pointer(&b.ptr)), b.size)
	done()
	if r != 0 {
		return nil, fmt.Errorf("%w (%d MB wanted, the GPU has %d MB in total)", check("cuMemAlloc", r), b.size>>20, c.Mem>>20)
	}
	if upload && len(items) > 0 {
		if err := b.Write(); err != nil {
			return nil, err
		}
	}
	return b, nil
}

// Alloc allocates device memory for n items with no host copy (Items stays nil): for big tables that only the GPU
// reads and writes. Use Zero, WriteFrom and ReadInto on it.
func Alloc[T any](c *Ctx, n int) (*Buffer[T], error) {
	b := &Buffer[T]{c: c}
	b.size = uintptr(n) * elemSize[T]()
	if b.size == 0 {
		b.size = 8
	}
	done := c.use()
	r, _, _ := pMemAlloc.Call(uintptr(unsafe.Pointer(&b.ptr)), b.size)
	done()
	if r != 0 {
		return nil, fmt.Errorf("%w (%d MB wanted, the GPU has %d MB in total)", check("cuMemAlloc", r), b.size>>20, c.Mem>>20)
	}
	return b, nil
}

// WriteFrom copies src to the device, starting at item off.
func (b *Buffer[T]) WriteFrom(off int, src []T) error {
	if len(src) == 0 {
		return nil
	}
	es := elemSize[T]()
	defer b.c.use()()
	r, _, _ := pMemcpyHtoD.Call(uintptr(b.ptr)+uintptr(off)*es, uintptr(unsafe.Pointer(&src[0])), uintptr(len(src))*es)
	runtime.KeepAlive(src)
	return check("cuMemcpyHtoD", r)
}

// ReadInto fills dst from the device, starting at item off.
func (b *Buffer[T]) ReadInto(off int, dst []T) error {
	if len(dst) == 0 {
		return nil
	}
	es := elemSize[T]()
	defer b.c.use()()
	r, _, _ := pMemcpyDtoH.Call(uintptr(unsafe.Pointer(&dst[0])), uintptr(b.ptr)+uintptr(off)*es, uintptr(len(dst))*es)
	runtime.KeepAlive(dst)
	return check("cuMemcpyDtoH", r)
}

// Write copies Items to the device.
func (b *Buffer[T]) Write() error { return b.WriteN(0, len(b.Items)) }

// WriteN copies n items starting at item off to the device.
func (b *Buffer[T]) WriteN(off, n int) error {
	if n <= 0 {
		return nil
	}
	es := elemSize[T]()
	defer b.c.use()()
	r, _, _ := pMemcpyHtoD.Call(uintptr(b.ptr)+uintptr(off)*es, uintptr(unsafe.Pointer(&b.Items[off])), uintptr(n)*es)
	runtime.KeepAlive(b.Items)
	return check("cuMemcpyHtoD", r)
}

// Read copies the device contents into Items.
func (b *Buffer[T]) Read() error { return b.ReadN(0, len(b.Items)) }

// ReadN copies n items starting at item off from the device.
func (b *Buffer[T]) ReadN(off, n int) error {
	if n <= 0 {
		return nil
	}
	es := elemSize[T]()
	defer b.c.use()()
	r, _, _ := pMemcpyDtoH.Call(uintptr(unsafe.Pointer(&b.Items[off])), uintptr(b.ptr)+uintptr(off)*es, uintptr(n)*es)
	runtime.KeepAlive(b.Items)
	return check("cuMemcpyDtoH", r)
}

// Zero fills n items starting at item off with zero bytes on the device (Items is not changed).
func (b *Buffer[T]) Zero(off, n int) error {
	if n <= 0 {
		return nil
	}
	es := elemSize[T]()
	defer b.c.use()()
	r, _, _ := pMemsetD8.Call(uintptr(b.ptr)+uintptr(off)*es, 0, uintptr(n)*es)
	return check("cuMemsetD8", r)
}

// Release frees the device memory.
func (b *Buffer[T]) Release() {
	if b.ptr != 0 {
		done := b.c.use()
		pMemFree.Call(uintptr(b.ptr))
		done()
		b.ptr = 0
	}
}
