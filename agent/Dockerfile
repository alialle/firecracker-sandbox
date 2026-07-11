# Defines the CONTENTS of the guest rootfs image (not run as a container itself —
# scripts/build-rootfs.sh exports this filesystem into an ext4 image for Firecracker).
FROM debian:bookworm-slim

RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 python3-minimal \
    nodejs npm \
    golang-go \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY agent.py /agent/agent.py
COPY init.sh /agent/init.sh
RUN chmod +x /agent/init.sh

# init.sh is launched as PID 1 by the kernel boot args (init=/agent/init.sh)
