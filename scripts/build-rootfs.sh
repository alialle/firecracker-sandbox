#!/usr/bin/env bash
# Builds agent/Dockerfile into a Docker image, exports its filesystem,
# and packs it into an ext4 image Firecracker can boot as the root drive.
# Needs: docker, and root (for mount/mkfs).
set -euo pipefail

WORK_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ARTIFACTS="${WORK_DIR}/artifacts"
IMAGE_TAG="fc-sandbox-rootfs:latest"
ROOTFS_SIZE_MB=1024
OUT="${ARTIFACTS}/rootfs.ext4"

mkdir -p "${ARTIFACTS}"

echo "==> Building guest filesystem image with Docker"
docker build -t "${IMAGE_TAG}" "${WORK_DIR}/agent"

CONTAINER_ID=$(docker create "${IMAGE_TAG}")
trap 'docker rm -f "${CONTAINER_ID}" >/dev/null 2>&1 || true' EXIT

echo "==> Allocating ${ROOTFS_SIZE_MB}MB ext4 image at ${OUT}"
dd if=/dev/zero of="${OUT}" bs=1M count="${ROOTFS_SIZE_MB}" status=none
mkfs.ext4 -q "${OUT}"

MNT=$(mktemp -d)
sudo mount -o loop "${OUT}" "${MNT}"
trap 'sudo umount "${MNT}" 2>/dev/null || true; rmdir "${MNT}" 2>/dev/null || true; docker rm -f "${CONTAINER_ID}" >/dev/null 2>&1 || true' EXIT

echo "==> Exporting container filesystem into the image"
docker export "${CONTAINER_ID}" | sudo tar -x -C "${MNT}"

sudo umount "${MNT}"
rmdir "${MNT}"
docker rm -f "${CONTAINER_ID}" >/dev/null

echo "==> Done: ${OUT}"
echo "    Boot args expected by init.sh: 'init=/agent/init.sh'"
echo "    Next: cd orchestrator && pip install -r requirements.txt && sudo python3 server.py"
