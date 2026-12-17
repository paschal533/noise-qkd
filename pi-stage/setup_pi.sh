#!/usr/bin/env bash
# Stage 1 setup for one Raspberry Pi 5 (Raspberry Pi OS 64-bit, arm64).
#
# Builds Nim 2.2.14 from source if it is missing, clones this repository,
# fetches the dependencies with nimble, builds the two NoiseQKD demo programs
# and runs the one-machine demo (run_demo.py) on this Pi.
#
# NOT RUN ON A PI YET. Only syntax-checked. Expect to fix things on the first
# run; PLAN.md lists the likely ones.
#
# Usage:   ./setup_pi.sh <repository URL or path>
# Options (environment):
#   WORK=~/noise-qkd-work  where everything goes
#   JOBS=2                 C compiler jobs (lower it if the Pi runs out of memory)
#
# It asks for sudo once, for apt. It downloads from nim-lang.org and, through
# nimble, from GitHub. It does not touch GPIO and opens no port beyond
# 127.0.0.1.

set -euo pipefail

NIM_VERSION=2.2.14
WORK="${WORK:-$HOME/noise-qkd-work}"
JOBS="${JOBS:-2}"
REPO="${1:-}"

say() { printf '\n== %s\n' "$*"; }
die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

[ -n "$REPO" ] || die "usage: $0 <repository URL or path>"
[ -e "$REPO" ] && REPO="$(readlink -f "$REPO")"
[ "$(uname -m)" = "aarch64" ] ||
  die "this is $(uname -m), not aarch64: use the 64-bit Raspberry Pi OS"

mkdir -p "$WORK"
LOG="$WORK/setup-$(date +%Y%m%d-%H%M%S).log"
exec > >(tee -a "$LOG") 2>&1
say "log: $LOG"
uname -a
grep -E 'PRETTY_NAME' /etc/os-release || true

say "1/5 system packages (sudo apt)"
sudo apt-get update
sudo apt-get install -y build-essential git curl xz-utils python3 ca-certificates

say "2/5 Nim $NIM_VERSION"
NIM_DIR="$WORK/nim-$NIM_VERSION"
export PATH="$NIM_DIR/bin:$PATH"
if nim --version 2>/dev/null | head -1 | grep -q "Version $NIM_VERSION"; then
  echo "already there: $(command -v nim)"
else
  cd "$WORK"
  curl -fL -o "nim-$NIM_VERSION.tar.xz" \
    "https://nim-lang.org/download/nim-$NIM_VERSION.tar.xz"
  tar -xf "nim-$NIM_VERSION.tar.xz"
  cd "$NIM_DIR"
  sh build.sh                    # the C sources shipped in the tarball
  bin/nim c --skipUserCfg --skipParentCfg koch
  ./koch boot -d:release
  ./koch tools                   # builds nimble among others
fi
nim --version | head -1
nimble --version | head -1

say "3/5 source"
SRC="$WORK/noise-qkd"
if [ -d "$SRC/.git" ]; then
  git -C "$SRC" pull --ff-only
else
  git clone "$REPO" "$SRC"
fi
git -C "$SRC" log -1 --format='head %h %s'

say "4/5 dependencies (nimble, with nim-libp2p at its pinned revision)"
cd "$SRC"
nimble --noLockfile -l setup -y
grep -c -- '--path' nimble.paths
grep -i 'chronos' nimble.paths || die "no chronos in nimble.paths"
grep -i 'libp2p' nimble.paths || die "no libp2p in nimble.paths"

say "5/5 build the demo, then run it on this Pi alone"
cd "$SRC/demo"
build() { # build <extra nim flags...>
  local prog
  for prog in qkd_listen qkd_dial; do
    nim c -d:release --parallelBuild:"$JOBS" "$@" --outdir:. "$prog.nim" || return 1
  done
}
ASM=on
if ! build; then
  say "build with BoringSSL assembly failed; trying without it"
  ASM=off
  build -d:BORINGSSL_USE_ASM=false || die "build failed both ways, see $LOG"
fi
echo "BORINGSSL_ASM=$ASM"

python3 run_demo.py && RESULT=DEMO_OK || RESULT=DEMO_FAILED

say "summary"
echo "result            $RESULT"
echo "BoringSSL asm     $ASM"
echo "source            $(git -C "$SRC" log -1 --format=%h)"
echo "demo directory    $SRC/demo"
echo "log               $LOG"
[ "$RESULT" = DEMO_OK ]
