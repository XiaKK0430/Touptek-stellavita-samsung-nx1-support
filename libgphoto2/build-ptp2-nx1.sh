#!/usr/bin/env bash
# Build the Samsung NX1 libgphoto2 ptp2 backend (ptp2-nx1.so) for ARMv7 (armhf).
#
# Prerequisites:
#   - arm-linux-gnueabihf-gcc (gcc-arm-linux-gnueabihf)
#   - An ARMv7 sysroot containing libgphoto2, libgphoto2_port, libxml2, libjpeg headers & libs
#     (for example copied from your StellaVita or a Debian armhf sysroot)
#   - Upstream libgphoto2 checkout at commit c657244 (https://github.com/gphoto/libgphoto2)
#
# Usage:
#   SYSROOT=/path/to/armhf-sysroot LIBGPHOTO2_SRC=/path/to/libgphoto2 ./build-ptp2-nx1.sh [output_dir]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT_DIR="${1:-$SCRIPT_DIR/out}"
SYSROOT="${SYSROOT:?Set SYSROOT to an ARMv7 armhf sysroot directory}"
LIBGPHOTO2_SRC="${LIBGPHOTO2_SRC:?Set LIBGPHOTO2_SRC to an upstream libgphoto2 checkout (commit c657244)}"
CC="${CC:-arm-linux-gnueabihf-gcc}"
JPEG_INCLUDE_DIR="${JPEG_INCLUDE_DIR:-$SYSROOT/usr/include}"
JPEG_ARCH_INCLUDE_DIR="${JPEG_ARCH_INCLUDE_DIR:-$SYSROOT/usr/include/arm-linux-gnueabihf}"

WORK="$(mktemp -d "${TMPDIR:-/tmp}/nx1-ptp2-build.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

cp -r "$LIBGPHOTO2_SRC" "$WORK/libgphoto2"
cp "$SCRIPT_DIR"/camlibs/ptp2/samsung-nx*.c "$SCRIPT_DIR"/camlibs/ptp2/samsung-nx*.h "$WORK/libgphoto2/camlibs/ptp2/"
for f in config.c library.c ptp.c ptp-private.h ptp.h Makefile-files meson.build; do
    sed -i 's/\r$//' "$WORK/libgphoto2/camlibs/ptp2/$f"
done
(cd "$WORK/libgphoto2" && patch -p1 < "$SCRIPT_DIR/libgphoto2-nx1.patch")

mkdir -p "$WORK/include/libgphoto2" "$WORK/obj" "$OUT_DIR"

cat > "$WORK/include/config.h" <<'EOF'
#define ENABLE_NLS 1
#define GETTEXT_PACKAGE_LIBGPHOTO2 "libgphoto2-6"
#define GETTEXT_PACKAGE_LIBGPHOTO2_PORT "libgphoto2_port-12"
#define HAVE_ERRNO_H 1
#define HAVE_GMTIME_R 1
#define HAVE_ICONV 1
#define HAVE_ICONV_H 1
#define HAVE_INET_ATON 1
#define HAVE_JPEGLIB_H 1
#define HAVE_LANGINFO_H 1
#define HAVE_LIBJPEG 1
#define HAVE_LIBXML2 1
#define HAVE_LIBXML_PARSER_H 1
#define HAVE_LIMITS_H 1
#define HAVE_LOCALE_H 1
#define HAVE_SETENV 1
#define HAVE_SNPRINTF 1
#define HAVE_STDIO_H 1
#define HAVE_STDLIB_H 1
#define HAVE_STRING_H 1
#define HAVE_STRNCPY 1
#define HAVE_SYS_SELECT_H 1
#define HAVE_SYS_TIME_H 1
#define HAVE_UNISTD_H 1
#define HAVE_VA_COPY 1
#define JPEG_SIZE unsigned long
#define LOCALEDIR "/usr/local/share/locale"
#define MAIL_GPHOTO_DEVEL "<gphoto-devel@lists.sourceforge.net>"
#define PACKAGE_VERSION "2.5.34.1"
#define WORDS_BIGENDIAN 0
EOF

if [ -f "$SYSROOT/usr/local/include/gphoto2/gphoto2-endian.h" ]; then
    cp "$SYSROOT/usr/local/include/gphoto2/gphoto2-endian.h" "$WORK/include/libgphoto2/gphoto2-endian.h"
elif [ -f "$SYSROOT/usr/include/gphoto2/gphoto2-endian.h" ]; then
    cp "$SYSROOT/usr/include/gphoto2/gphoto2-endian.h" "$WORK/include/libgphoto2/gphoto2-endian.h"
elif [ -f "${ENDIAN_HEADER:-}" ]; then
    cp "$ENDIAN_HEADER" "$WORK/include/libgphoto2/gphoto2-endian.h"
else
    echo "Missing gphoto2-endian.h (set ENDIAN_HEADER or provide in SYSROOT)" >&2
    exit 1
fi

GCC_INC="$("$CC" -print-file-name=include)"
LIBGCC="$("$CC" -print-libgcc-file-name)"

CFLAGS=(
    "--sysroot=$SYSROOT"
    -nostdinc
    -isystem "$GCC_INC"
    "-I$SYSROOT/usr/local/include"
    "-I$WORK/include"
    "-I$WORK/libgphoto2"
    "-I$WORK/libgphoto2/libgphoto2"
    "-I$WORK/libgphoto2/libgphoto2_port"
    -isystem "$SYSROOT/usr/include/arm-linux-gnueabihf"
    -isystem "$SYSROOT/usr/include"
    -isystem "$SYSROOT/usr/include/libxml2"
    -isystem "$JPEG_INCLUDE_DIR"
    -isystem "$JPEG_ARCH_INCLUDE_DIR"
    "-ffile-prefix-map=$WORK/libgphoto2=."
    -std=gnu99 -O2 -fPIC -Wall -Wextra -Wno-unused-parameter
    -Werror=implicit-function-declaration -D_GPHOTO2_INTERNAL_CODE
)

UNITS=(ptp.c library.c usb.c ptpip.c config.c olympus-wrap.c chdk.c fujiptpip.c samsung-nx.c)
OBJS=()
for unit in "${UNITS[@]}"; do
    obj="$WORK/obj/${unit}.o"
    (cd "$WORK/libgphoto2" && "$CC" "${CFLAGS[@]}" -iquote camlibs/ptp2 -c "camlibs/ptp2/$unit" -o "$obj")
    OBJS+=("$obj")
done

"$CC" "--sysroot=$SYSROOT" -shared -nostdlib -Wl,--no-undefined \
    "-Wl,-rpath-link,$SYSROOT/usr/local/lib/arm-linux-gnueabihf" \
    "-Wl,-rpath-link,$SYSROOT/usr/lib/arm-linux-gnueabihf" \
    "-L$SYSROOT/usr/local/lib/arm-linux-gnueabihf" \
    "-L$SYSROOT/usr/lib/arm-linux-gnueabihf" \
    -Wl,-soname,ptp2-nx1.so \
    "${OBJS[@]}" \
    -l:libgphoto2.so.6 -l:libgphoto2_port.so.12 -l:libxml2.so.2 -l:libjpeg.so.62 \
    "$LIBGCC" -lc -lm \
    -o "$OUT_DIR/ptp2-nx1.so"

sha256sum "$OUT_DIR/ptp2-nx1.so"
