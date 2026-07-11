#!/usr/bin/env bash
# Installs Firecracker + jailer and downloads a guest kernel image.
# Must be run on a Linux host with /dev/kvm. Run with sudo.
set -euo pipefail

FC_VERSION="v1.7.0"
ARCH="$(uname -m)"
INSTALL_DIR="/usr/local/bin"
WORK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KERNEL_DIR="${WORK_DIR}/artifacts"

if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run as root (sudo ./scripts/setup-host.sh)" >&2
  exit 1
fi

if [[ ! -e /dev/kvm ]]; then
  echo "ERROR: /dev/kvm not found. This host can't run Firecracker microVMs." >&2
  echo "You need a bare-metal Linux box or a cloud VM with nested virtualization enabled." >&2
  exit 1
fi

echo "==> /dev/kvm found, good."
mkdir -p "${KERNEL_DIR}"

echo "==> Downloading Firecracker ${FC_VERSION} (${ARCH})"
curl -fsSL -o /tmp/firecracker.tgz \
  "https://github.com/firecracker-microvm/firecracker/releases/download/${FC_VERSION}/firecracker-${FC_VERSION}-${ARCH}.tgz"
tar -xzf /tmp/firecracker.tgz -C /tmp
install -m 0755 "/tmp/release-${FC_VERSION}-${ARCH}/firecracker-${FC_VERSION}-${ARCH}" "${INSTALL_DIR}/firecracker"
install -m 0755 "/tmp/release-${FC_VERSION}-${ARCH}/jailer-${FC_VERSION}-${ARCH}" "${INSTALL_DIR}/jailer"

echo "==> Downloading a minimal guest kernel"
curl -fsSL -o "${KERNEL_DIR}/vmlinux.bin" \
  "https://s3.amazonaws.com/spec.ccfc.min/firecracker-ci/v1.7/${ARCH}/vmlinux-5.10.bin"

echo "==> Setting /dev/kvm group permissions (adds 'kvm' group access)"
groupadd -f kvm
chown root:kvm /dev/kvm
chmod 0660 /dev/kvm
echo "    Add your user to the kvm group to avoid needing sudo: sudo usermod -aG kvm \$USER"

echo "==> Done. firecracker: $(firecracker --version | head -1)"
echo "    Kernel image at: ${KERNEL_DIR}/vmlinux.bin"
echo "    Next: ./scripts/build-rootfs.sh"
