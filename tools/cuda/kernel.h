// Shared header of the tools' CUDA kernels (included by every <tool>/kernel.cu).
//
// Sizes are fixed here because `long` is 32 bits in CUDA on Windows: use these names, and the ULL suffix on 64-bit
// constants (1ULL << 40, never 1UL << 40).
#pragma once

typedef unsigned long long ulong;   // 64 bits
typedef unsigned int uint;          // 32 bits
typedef unsigned short ushort;
typedef unsigned char uchar;

#define KERNEL extern "C" __global__       // a kernel entry point, found by name from the Go side
#define DEV static __device__ __forceinline__   // a helper function

// One GPU thread's index within the launch, within its block, and the block size (cuda.Kernel.Launch: `global`
// threads in blocks of `local`).
#define GID ((ulong)blockIdx.x * blockDim.x + threadIdx.x)
#define LID (threadIdx.x)
#define LSIZE (blockDim.x)

// Hit counters: returns the value before the add, so `uint i = ATOMIC_INC(nhits); if (i < maxhits) out[i] = ...`.
#define ATOMIC_INC(p) atomicAdd((unsigned int *)(p), 1u)
#define ATOMIC_ADD(p, v) atomicAdd((unsigned int *)(p), (unsigned int)(v))
