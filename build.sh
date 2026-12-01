#!/usr/bin/env bash
# Builds the cracking tools into bin\ (Windows; run from Git Bash).
#
#   ./build.sh [tool ...]      # default: all
#   ./build.sh --no-cgo [tool ...]   # skip the cgo tools (cpuprod), e.g. on a machine without gcc; same as
#                              # STINGRAY_NO_CGO=1
#   ./build.sh kernels         # recompile the GPU kernels (tools/<tool>/kernel.cu -> kernel.ptx); needs NVRTC, see
#                              # tools/cuda/mkptx.py. Only after editing a kernel: the .ptx files are committed.
#
# Needs Go 1.25+ and nothing else for every tool but one: the GPU tools are pure Go and talk to the NVIDIA driver
# (CUDA) directly, with their kernels embedded as PTX. They run on NVIDIA GPUs only.
# cpuprod, gpuprod's search on CPU threads (C + AVX2), is built with cgo and needs gcc on PATH (e.g. `scoop install gcc`).
#
# Sources: tools/<tool>/ (any Stingray game) and games/<game>/tools/<tool>/ (that game's archive readers).
#
# Windows Defender may scan newly built .exe files, which can slow their first run, and it has been seen to flag a
# freshly built Go binary as `Bearfoos!ml` (a machine-learning false positive). An exclusion for this repo's bin
# folder avoids both (admin PowerShell):
#   Add-MpPreference -ExclusionPath "<repo>\bin"
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
OUT="$ROOT/bin"
mkdir -p "$OUT/.gotmp"
export GOTMPDIR="$OUT/.gotmp"      # `go build` links in a temp folder first; keep it inside the excluded folder
# Windows convenience: scoop's gcc (for cpuprod's cgo) is used when it is installed but not on PATH.
for g in "$HOME/scoop/apps/gcc/current/bin"; do [ -d "$g" ] && export PATH="$g:$PATH"; done

NO_CGO="${STINGRAY_NO_CGO:-0}"
if [ "${1:-}" = --no-cgo ]; then
  NO_CGO=1
  shift
fi

if [ "${1:-}" = kernels ]; then
  shift
  python "$ROOT/tools/cuda/mkptx.py" "$@"
  exit 0
fi

# Every tool, in build order; `:cgo` marks a tool built with cgo (needs gcc).
TOOLS=(gpuq hashprobe namehash gpuprod cpuprod:cgo gpumitm gputhin gpusolve gpulen gpupeel gpukey lockey fnvmitm mitm
       reslist resdump unitbones)
declare -A CGO=()
ALL=()
for e in "${TOOLS[@]}"; do
  t="${e%%:*}"
  ALL+=("$t")
  if [ "$e" = "$t:cgo" ]; then CGO[$t]=1; else CGO[$t]=0; fi
done
tools=("$@")
[ ${#tools[@]} -eq 0 ] && tools=("${ALL[@]}")
for t in "${tools[@]}"; do
  [ -n "${CGO[$t]:-}" ] || { echo "unknown tool: $t (tools: ${ALL[*]})" >&2; exit 2; }
  if [ "${CGO[$t]}" = 1 ] && [ "$NO_CGO" = 1 ]; then
    echo "skipped bin/$t.exe (cgo tool; --no-cgo)"
    continue
  fi
  src="$ROOT/tools/$t"
  [ -d "$src" ] || src="$(ls -d "$ROOT"/games/*/tools/"$t" 2>/dev/null | head -1)"
  [ -d "$src" ] || { echo "no source folder for $t" >&2; exit 2; }
  ( cd "$src" && CGO_ENABLED="${CGO[$t]}" go build -o "$OUT/$t.exe" . )
  echo "built bin/$t.exe"
done
