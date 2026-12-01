#!/usr/bin/env python3
"""Compile the tools' CUDA kernels to PTX with NVIDIA's runtime compiler (NVRTC). No Visual Studio and no full CUDA
toolkit are needed: only the NVRTC library.

  python tools/cuda/mkptx.py [tool ...]        # default: every tools/<tool>/kernel.cu  ->  tools/<tool>/kernel.ptx

The PTX files are committed, so building the tools needs only Go. Run this after editing a kernel.cu or kernel.h.

Where NVRTC comes from (first found): the folder in NVRTC_DIR; work/_cuda/nvrtc (a local pip install, below); an
installed CUDA toolkit (CUDA_PATH); the nvidia-cuda-nvrtc package of the current Python.

  python -m pip install --target work/_cuda/nvrtc nvidia-cuda-nvrtc-cu12

PTX is an intermediate form: the NVIDIA driver compiles it for whatever GPU runs the tool. --gpu-architecture below
is only the oldest GPU generation the code may assume (compute_61 = GTX 10 series).
"""
import ctypes
import glob
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)
ROOT = os.path.dirname(TOOLS)
# MKPTX_ARCH overrides the architecture (e.g. compute_75, compute_89); MKPTX_OPTS adds options (space separated);
# MKPTX_OUT writes <tool>/<MKPTX_OUT> instead of kernel.ptx. All three are for experiments.
OPTS = ['--gpu-architecture=' + os.environ.get('MKPTX_ARCH', 'compute_61'), '-I' + HERE, '--std=c++14',
        '-default-device'] + os.environ.get('MKPTX_OPTS', '').split()
OUTNAME = os.environ.get('MKPTX_OUT', 'kernel.ptx')


def find_nvrtc():
    dirs = [os.environ.get('NVRTC_DIR', ''), os.path.join(ROOT, 'work', '_cuda', 'nvrtc', 'nvidia', 'cuda_nvrtc', 'bin')]
    if os.environ.get('CUDA_PATH'):
        dirs += [os.path.join(os.environ['CUDA_PATH'], 'bin'), os.path.join(os.environ['CUDA_PATH'], 'bin', 'x64')]
    for p in sys.path:
        dirs.append(os.path.join(p, 'nvidia', 'cuda_nvrtc', 'bin'))
    for d in dirs:
        hits = sorted(f for f in glob.glob(os.path.join(d, 'nvrtc64_*.dll')) if '.alt.' not in f) if d else []
        if hits:
            return hits[-1]
    sys.exit('NVRTC not found. Install it with:\n  python -m pip install --target work/_cuda/nvrtc nvidia-cuda-nvrtc-cu12')


def compile_ptx(lib, src_path):
    src = open(src_path, 'rb').read()
    prog = ctypes.c_void_p()
    name = os.path.basename(src_path).encode()
    r = lib.nvrtcCreateProgram(ctypes.byref(prog), src, name, 0, None, None)
    if r:
        sys.exit('nvrtcCreateProgram failed: %d' % r)
    opts = (ctypes.c_char_p * len(OPTS))(*[o.encode() for o in OPTS])
    r = lib.nvrtcCompileProgram(prog, len(OPTS), opts)
    n = ctypes.c_size_t()
    lib.nvrtcGetProgramLogSize(prog, ctypes.byref(n))
    log = ctypes.create_string_buffer(n.value)
    lib.nvrtcGetProgramLog(prog, log)
    text = log.value.decode(errors='replace').strip()
    if r:
        sys.exit('%s: compile failed\n%s' % (src_path, text))
    if text:
        print(text)
    lib.nvrtcGetPTXSize(prog, ctypes.byref(n))
    ptx = ctypes.create_string_buffer(n.value)
    lib.nvrtcGetPTX(prog, ptx)
    lib.nvrtcDestroyProgram(ctypes.byref(prog))
    return ptx.value


def main():
    dll = find_nvrtc()
    os.add_dll_directory(os.path.dirname(dll))
    # NVRTC loads nvrtc-builtins*.dll by name at compile time, which add_dll_directory does not cover
    os.environ['PATH'] = os.path.dirname(dll) + os.pathsep + os.environ.get('PATH', '')
    lib = ctypes.CDLL(dll)
    lib.nvrtcCreateProgram.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int,
                                       ctypes.c_void_p, ctypes.c_void_p]
    lib.nvrtcCompileProgram.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_char_p)]
    for f in ('nvrtcGetProgramLogSize', 'nvrtcGetPTXSize'):
        getattr(lib, f).argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t)]
    for f in ('nvrtcGetProgramLog', 'nvrtcGetPTX'):
        getattr(lib, f).argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    lib.nvrtcDestroyProgram.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
    want = sys.argv[1:] or sorted(os.path.basename(os.path.dirname(p)) for p in glob.glob(os.path.join(TOOLS, '*', 'kernel.cu')))
    for t in want:
        src = os.path.join(TOOLS, t, 'kernel.cu')
        if not os.path.isfile(src):
            sys.exit('no %s' % src)
        ptx = compile_ptx(lib, src)
        with open(os.path.join(TOOLS, t, OUTNAME), 'wb') as f:
            f.write(ptx)
        print('%s: %s %d bytes (NVRTC %s)' % (t, OUTNAME, len(ptx), os.path.basename(dll)))


if __name__ == '__main__':
    main()
