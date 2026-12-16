#!/bin/sh
# Boot a disposable amd64 or arm64 guest. Inputs must be trusted, checksum-verified artifacts.
set -eu
umask 077
if [ "$#" != 4 ]; then
    echo "Usage: $0 DEBIAN_GENERICCLOUD.qcow2 GUI.tar.gz MOEX.tar.gz|- CPYTHON_ROOT" >&2
    exit 2
fi
os=$(realpath "$1")
gui=$(realpath "$2")
if [ "$3" != - ]; then engine=$(realpath "$3"); fi
python=$(realpath "$4")
guest=$(realpath "$(dirname "$0")/systemd-guest.sh")
test -x "$python/bin/python3.14"
arch=${DECK_VM_ARCH:-x86_64}
case "$arch" in
    x86_64)
        marker=X86_64-ENGINE
        platform=x86_64-manylinux_2_36
        set -- "$@" qemu-system-x86_64 -cpu max -serial stdio -serial file:guest.log ;;
    aarch64)
        marker=ARM64-ENGINE
        platform=aarch64-manylinux_2_36
        firmware=$(realpath "${ARM64_EFI:?Set ARM64_EFI to QEMU_EFI.fd}")
        test -s "$firmware"
        set -- "$@" qemu-system-aarch64 -machine virt -cpu cortex-a72 -bios "$firmware" \
            -serial stdio -device virtio-serial-pci -chardev file,id=report,path=guest.log \
            -device virtserialport,chardev=report,name=deck-report ;;
    *) echo "Unsupported DECK_VM_ARCH" >&2; exit 2 ;;
esac
work=$(mktemp -d)
work=$(realpath "$work")
trap 'rm -rf -- "$work"' EXIT
cd "$work"
export TMPDIR="$work"
mkdir seed payload
cp "$guest" seed/user-data
printf 'instance-id: deck-check\nlocal-hostname: deck-vm\n' >seed/meta-data
xorriso -as mkisofs -quiet -V cidata -J -R -o seed.iso seed
app=payload/nautilus-deck
tar -xzf "$gui" -C payload
if [ "$3" = - ]; then
    test -s "$app/$marker"
    (cd "$app" && sha256sum -c "$marker")
else
    test ! -e "$app/.engine"
    tar -xzf "$engine" -C "$app"
fi
test -s "$app/.engine/SHA256SUMS"
python3 -IB "$app/deploy/check_native.py" --arch "$arch" --engine "$app/.engine/python"
cp -a "$python" payload/python
venv="$app/.venv"
mkdir -p "$venv/bin"
ln -s /opt/python/bin/python3.14 "$venv/bin/python"
printf 'home = /opt/python/bin\ninclude-system-site-packages = false\nversion = 3.14\n' >"$venv/pyvenv.cfg"
# Minimal cloud images lack the system libpq used by the regular x86 installation.
pq=$(sed -n 's/^psycopg==\([0-9.]*\)$/\1/p' "$app/requirements.lock")
test -n "$pq"
uv pip install --python-version 3.14 --python-platform "$platform" --only-binary=:all: --link-mode copy \
    --target "$venv/lib/python3.14/site-packages" -r "$app/requirements.lock" "psycopg-binary==$pq"
python3 -IB "$app/deploy/check_native.py" --arch "$arch" "$venv/lib"
size=$(du -sm payload | cut -f1)
truncate -s "$((size + 512))M" opt.img
mkfs.ext4 -q -L DECKOPT -d payload opt.img
# All guest writes go to overlays. No host shares, management socket or NIC.
ln -s "$os" debian.qcow2
status=0
shift 4
timeout 600 "$@" -accel tcg -smp 2 -m 2048 -nic none \
    -display none -monitor none -no-reboot -smbios type=1,serial=deck-acceptance \
    -drive file=debian.qcow2,if=virtio,format=qcow2,snapshot=on \
    -drive file=seed.iso,if=virtio,format=raw,readonly=on \
    -drive file=opt.img,if=virtio,format=raw,snapshot=on >console.log 2>&1 || status=$?
if [ "$status" != 0 ] || ! grep -q "^PASS Guest architecture $arch" guest.log || ! grep -q '^PASS Deck VM' guest.log; then
    tail -20 console.log >&2
    cat guest.log >&2
    exit 1
fi
grep -E '^(START Deck VM|systemd [0-9]|PASS )' guest.log
