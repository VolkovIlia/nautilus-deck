#!/bin/sh
# Build the MOEX snapshot against a separate Debian 12 sysroot on Linux x86_64.
set -eu
umask 077
cd "$(dirname "$0")/.."
root=$PWD
fork=${FORK:-"$root/../nautilus_trader-moex-tbank"}
revision=$(git -C "$fork" rev-parse --verify "${FORK_REV:-HEAD}^{commit}")
target=x86_64-unknown-linux-gnu
test "$(uname -m)" = x86_64
: "${X86_SYSROOT:?Set X86_SYSROOT to the x86_64 Debian 12 sysroot}"
X86_SYSROOT=$(realpath "$X86_SYSROOT")
PYO3_PYTHON=${PYO3_PYTHON:-"$root/.venv/bin/python"}
export X86_SYSROOT PYO3_PYTHON
"$PYO3_PYTHON" -I -c 'import sys; assert sys.version_info[:2] == (3, 14)'
for tool in clang clang++ llvm-ar ld.lld readelf cargo; do command -v "$tool" >/dev/null; done
build="$root/dist/x86_64-$revision"
mkdir -p "$build"
work=$(mktemp -d "$build/work.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
output="$root/dist/moex-$target-$revision.tar.gz"
test ! -e "$output" || { echo "Existing archive retained: $output" >&2; exit 1; }
export CARGO_TARGET_DIR="$build/target" TMPDIR="$work"
cat > "$build/cc-x86" <<'CC'
#!/bin/sh
exec clang --sysroot="$X86_SYSROOT" -fuse-ld=lld -Wno-unused-command-line-argument "$@"
CC
sed 's/exec clang /exec clang++ /' "$build/cc-x86" > "$build/cxx-x86"
chmod +x "$build/cc-x86" "$build/cxx-x86"
export CC_x86_64_unknown_linux_gnu="$build/cc-x86" CXX_x86_64_unknown_linux_gnu="$build/cxx-x86"
export AR_x86_64_unknown_linux_gnu=llvm-ar
export CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER="$build/cc-x86"
echo 'int main(){return 0;}' | "$build/cc-x86" -x c - -o "$work/probe"
export RUSTFLAGS="-C target-cpu=x86-64 -C relocation-model=pic -C link-arg=-Wl,--gc-sections"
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
python3 -IB deploy/check_glibc.py "$CARGO_TARGET_DIR/$target/release/libnautilus_pyo3.so"
snapshot="$work/snapshot"
mkdir -p "$snapshot/python" "$snapshot/examples/live/russian" "$snapshot/schema/sql"
echo "$revision" > "$snapshot/BASE"
cp "$work/source/LICENSE" "$snapshot/"
cp -R "$work/source/python/nautilus_trader" "$snapshot/python/"
cp "$work/source/examples/live/russian/"*.py "$snapshot/examples/live/russian/"
cp "$work/source/schema/sql/"*.sql "$snapshot/schema/sql/"
cp "$CARGO_TARGET_DIR/$target/release/libnautilus_pyo3.so" \
    "$snapshot/python/nautilus_trader/_libnautilus.cpython-314-x86_64-linux-gnu.so"
python3 -I deck/engine.py "$snapshot" --create
python3 -I deck/engine.py "$snapshot" --pack "$output"
