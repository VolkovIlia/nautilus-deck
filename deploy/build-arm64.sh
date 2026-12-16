#!/bin/sh
# Cross-build a separate ARM64 engine from committed source on a Linux workstation.
set -eu
umask 077
cd "$(dirname "$0")/.."
root=$PWD
fork=${FORK:-"$root/../nautilus_trader-moex-tbank"}
revision=$(git -C "$fork" rev-parse --verify "${FORK_REV:-HEAD}^{commit}")
target=aarch64-unknown-linux-gnu
build="$root/dist/arm64-$revision"
mkdir -p "$build"
work=$(mktemp -d "$build/work.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
output="$root/dist/moex-$target-$revision.tar.gz"
test ! -e "$output" || { echo "Existing archive retained: $output" >&2; exit 1; }
: "${ARM64_PYTHON:?Set ARM64_PYTHON to the ARM64 CPython 3.14 executable}"
: "${ARM64_SYSROOT:?Set ARM64_SYSROOT to the ARM64 Linux sysroot}"
ARM64_PYTHON=$(realpath "$ARM64_PYTHON")
ARM64_SYSROOT=$(realpath "$ARM64_SYSROOT")
export ARM64_PYTHON ARM64_SYSROOT
test -s "$root/web/dist/index.html" && test -x "$ARM64_PYTHON" && test -d "$ARM64_SYSROOT" || {
    echo 'Build web/dist and check the target Python and sysroot paths first.' >&2
    exit 1
}
command -v "${QEMU_AARCH64:-qemu-aarch64}" >/dev/null
export PYO3_CROSS=1 PYO3_CROSS_PYTHON_VERSION=3.14
export PYO3_CROSS_LIB_DIR="$(dirname "$ARM64_PYTHON")/../lib/python3.14"
export CARGO_TARGET_DIR="$build/target" TMPDIR="$work"
# C and C++ dependencies must use the same glibc baseline as the target.
for compiler in clang clang++ llvm-ar ld.lld; do command -v "$compiler" >/dev/null; done
cat > "$build/cc-arm" <<'CC'
#!/bin/sh
exec clang --target=aarch64-linux-gnu --sysroot="$ARM64_SYSROOT" -fuse-ld=lld -Wno-unused-command-line-argument "$@"
CC
sed 's/exec clang /exec clang++ /' "$build/cc-arm" > "$build/cxx-arm"
chmod +x "$build/cc-arm" "$build/cxx-arm"
export CC_aarch64_unknown_linux_gnu="$build/cc-arm" CXX_aarch64_unknown_linux_gnu="$build/cxx-arm"
export AR_aarch64_unknown_linux_gnu=llvm-ar
echo 'int main(){return 0;}' | "$build/cc-arm" -x c - -o "$work/probe"
export CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER="$CC_aarch64_unknown_linux_gnu"
export RUSTFLAGS="${RUSTFLAGS:-} -C target-cpu=cortex-a72 -C relocation-model=pic -C link-arg=-Wl,--gc-sections"
export CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_CODEGEN_UNITS=32 CARGO_PROFILE_RELEASE_OPT_LEVEL=2
echo "Building $revision for $target"
git -C "$fork" archive -o "$work/source.tar" "$revision"
mkdir "$work/source"
tar -xf "$work/source.tar" -C "$work/source"
(
    cd "$work/source"
    cargo build --locked --release --target "$target" -p nautilus-pyo3 \
        --features extension-module,arrow,high-precision,postgres -j "${JOBS:-4}"
)
snapshot="$work/snapshot"
mkdir -p "$snapshot/python" "$snapshot/examples/live/russian" "$snapshot/schema/sql"
echo "$revision" > "$snapshot/BASE"
cp "$work/source/LICENSE" "$snapshot/"
cp -R "$work/source/python/nautilus_trader" "$snapshot/python/"
cp "$work/source/examples/live/russian/"*.py "$snapshot/examples/live/russian/"
cp "$work/source/schema/sql/"*.sql "$snapshot/schema/sql/"
cp "$CARGO_TARGET_DIR/$target/release/libnautilus_pyo3.so" \
    "$snapshot/python/nautilus_trader/_libnautilus.cpython-314-aarch64-linux-gnu.so"
python3 -I deck/engine.py "$snapshot" --create
./deploy/check-arm64.sh --snapshot "$snapshot"
python3 -I deck/engine.py "$snapshot" --pack "$output"
