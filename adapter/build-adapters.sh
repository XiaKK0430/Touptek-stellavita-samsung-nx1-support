#!/usr/bin/env bash
# Build the two RTLD_DEEPBIND isolation adapters (nx1-only.so and stock-ptp.so).
#
# Usage:
#   SYSROOT=/path/to/armhf-sysroot ./build-adapters.sh [output_dir]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT_DIR="${1:-$SCRIPT_DIR/out}"
SYSROOT="${SYSROOT:?Set SYSROOT to an ARMv7 armhf sysroot directory}"
CC="${CC:-arm-linux-gnueabihf-gcc}"
STOCK_PTP2_PATH="${STOCK_PTP2_PATH:-/usr/local/lib/arm-linux-gnueabihf/libgphoto2/2.5.32.1/ptp2.so}"
NX1_BACKEND_PATH="${NX1_BACKEND_PATH:-/opt/stellavita-nx1/backends/ptp2-nx1.so}"

GCC_INC="$("$CC" -print-file-name=include)"
LIBGCC="$("$CC" -print-libgcc-file-name)"
WORK="$(mktemp -d "${TMPDIR:-/tmp}/nx1-adapter-build.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$OUT_DIR"

build_one() {
    local name="$1"
    local nx1_only="$2"
    local backend_path="$3"
    "$CC" "--sysroot=$SYSROOT" -nostdinc \
        -isystem "$GCC_INC" \
        -isystem "$SYSROOT/usr/local/include" \
        -isystem "$SYSROOT/usr/include/arm-linux-gnueabihf" \
        -isystem "$SYSROOT/usr/include" \
        "-ffile-prefix-map=$SCRIPT_DIR=." \
        -std=c11 -D_GNU_SOURCE -O2 -fPIC -Wall -Wextra -Werror \
        "-DNX1_ONLY=$nx1_only" "-DBACKEND_PATH=\"$backend_path\"" -fvisibility=hidden \
        -c "$SCRIPT_DIR/adapter.c" -o "$WORK/${name}.o"

    "$CC" "--sysroot=$SYSROOT" -nostdlib \
        "-L$SYSROOT/usr/local/lib/arm-linux-gnueabihf" \
        "-L$SYSROOT/usr/lib/arm-linux-gnueabihf" \
        "-Wl,-rpath-link,$SYSROOT/usr/local/lib/arm-linux-gnueabihf" \
        "-Wl,-rpath-link,$SYSROOT/usr/lib/arm-linux-gnueabihf" \
        -shared -Wl,--no-undefined "-Wl,-soname,$name" \
        "$WORK/${name}.o" \
        -l:libgphoto2.so.6 -l:libgphoto2_port.so.12 -l:libdl.so.2 -l:libpthread.so.0 \
        -lc "$LIBGCC" -o "$OUT_DIR/$name"
}

build_one "nx1-only.so" 1 "$NX1_BACKEND_PATH"
build_one "stock-ptp.so" 0 "$STOCK_PTP2_PATH"
sha256sum "$OUT_DIR/nx1-only.so" "$OUT_DIR/stock-ptp.so"
