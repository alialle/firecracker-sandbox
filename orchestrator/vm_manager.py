"""
Boots a single-use Firecracker microVM, sends it one job over vsock,
reads the result, and tears the VM down. One VM per job = strong
isolation between untrusted executions, at the cost of a cold boot
each time (see README "Performance note" for the snapshot upgrade path).
"""
import json
import os
import shutil
import signal
import socket
import subprocess
import time
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ARTIFACTS = REPO_ROOT / "artifacts"
KERNEL_PATH = ARTIFACTS / "vmlinux.bin"
ROOTFS_TEMPLATE = ARTIFACTS / "rootfs.ext4"
CONFIG = json.loads((REPO_ROOT / "configs" / "vm-template.json").read_text())

RUN_DIR = Path("/tmp/fc-sandbox")
RUN_DIR.mkdir(exist_ok=True)

FIRECRACKER_BOOT_TIMEOUT_S = 5


class MicroVMError(RuntimeError):
    pass


class MicroVM:
    """One cold-booted, single-job Firecracker microVM."""

    def __init__(self):
        self.id = uuid.uuid4().hex[:8]
        self.workdir = RUN_DIR / self.id
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.api_sock = self.workdir / "api.sock"
        self.vsock_uds = self.workdir / "vsock.uds"
        # Each VM gets its own copy-on-write-ish rootfs copy so concurrent
        # jobs don't corrupt a shared disk image.
        self.rootfs_path = self.workdir / "rootfs.ext4"
        self.proc: subprocess.Popen | None = None

    # -- Firecracker API helpers (via curl over the UDS -- no extra deps) --
    def _api_put(self, path: str, body: dict):
        data = json.dumps(body)
        cmd = [
            "curl", "-s", "--unix-socket", str(self.api_sock),
            "-X", "PUT", f"http://localhost{path}",
            "-H", "Content-Type: application/json",
            "-d", data,
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        if result.returncode != 0:
            raise MicroVMError(f"curl failed for {path}: {result.stderr}")

    def _wait_for_api_socket(self):
        deadline = time.time() + FIRECRACKER_BOOT_TIMEOUT_S
        while time.time() < deadline:
            if self.api_sock.exists():
                return
            time.sleep(0.02)
        raise MicroVMError("firecracker API socket never appeared")

    def start(self):
        if not KERNEL_PATH.exists() or not ROOTFS_TEMPLATE.exists():
            raise MicroVMError(
                "Missing kernel/rootfs artifacts. Run scripts/setup-host.sh "
                "and scripts/build-rootfs.sh first."
            )
        shutil.copyfile(ROOTFS_TEMPLATE, self.rootfs_path)

        self.proc = subprocess.Popen(
            ["firecracker", "--api-sock", str(self.api_sock)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        self._wait_for_api_socket()

        self._api_put("/boot-source", {
            "kernel_image_path": str(KERNEL_PATH),
            "boot_args": CONFIG["boot_args"],
        })
        self._api_put("/drives/rootfs", {
            "drive_id": "rootfs",
            "path_on_host": str(self.rootfs_path),
            "is_root_device": True,
            "is_read_only": False,
        })
        self._api_put("/machine-config", {
            "vcpu_count": CONFIG["vcpu_count"],
            "mem_size_mib": CONFIG["mem_size_mib"],
        })
        self._api_put("/vsock", {
            "vsock_id": "vsock0",
            "guest_cid": CONFIG["vsock_guest_cid"],
            "uds_path": str(self.vsock_uds),
        })
        # network intentionally omitted -> sandboxed code has no network access
        self._api_put("/actions", {"action_type": "InstanceStart"})

    def run_job(self, job: dict, connect_timeout=3.0, recv_timeout=None) -> dict:
        """Connect to the guest agent over vsock, send the job, read the result."""
        port = CONFIG["vsock_agent_port"]
        deadline = time.time() + connect_timeout
        last_err = None
        sock = None
        # Guest agent may not be listening yet right after InstanceStart;
        # retry the UDS connect briefly.
        while time.time() < deadline:
            try:
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.connect(str(self.vsock_uds))
                sock.sendall(f"CONNECT {port}\n".encode())
                ack = sock.recv(64)
                if ack.startswith(b"OK"):
                    break
                sock.close()
                sock = None
            except (FileNotFoundError, ConnectionRefusedError) as e:
                last_err = e
                if sock:
                    sock.close()
                sock = None
                time.sleep(0.05)
        if sock is None:
            raise MicroVMError(f"could not connect to guest agent: {last_err}")

        timeout = recv_timeout or (job.get("timeout_s", 10) + 5)
        sock.settimeout(timeout)
        sock.sendall((json.dumps(job) + "\n").encode())
        chunks = []
        try:
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
                if chunk.endswith(b"\n"):
                    break
        finally:
            sock.close()

        raw = b"".join(chunks).decode("utf-8", errors="replace").strip()
        if not raw:
            raise MicroVMError("empty response from guest agent")
        return json.loads(raw)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        shutil.rmtree(self.workdir, ignore_errors=True)


def execute(language: str, code: str, timeout_s: int = 10) -> dict:
    """High-level entry point used by the HTTP server: boot -> run -> destroy."""
    vm = MicroVM()
    started = time.time()
    try:
        vm.start()
        result = vm.run_job({"language": language, "code": code, "timeout_s": timeout_s})
        result["duration_s"] = round(time.time() - started, 3)
        return result
    finally:
        vm.stop()


# TODO(next step): snapshot-and-resume pool. Boot one VM per language ahead of
# time, snapshot it right after the agent starts listening, and resume from
# that snapshot per job instead of a full cold boot. Cuts latency from
# ~500ms-1s down to low tens of ms. Firecracker supports this natively via
# the /snapshot/create and /snapshot/load API endpoints.
