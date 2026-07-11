#!/usr/bin/env python3
"""
Runs INSIDE the Firecracker guest as PID 1's child (see init.sh).
Listens on AF_VSOCK, accepts exactly one job, executes it, writes the
result back, then exits (init.sh will respawn it, but the host normally
tears the whole VM down right after reading the response — see
orchestrator/vm_manager.py).

Firecracker's vsock device is host-initiated: the host connects to a
Unix Domain Socket, then sends "CONNECT <port>\n". The guest must be
listening on AF_VSOCK at that port for the kernel-side proxy to work.
"""
import json
import socket
import subprocess
import sys

LISTEN_PORT = 5252
JOB_TIMEOUT_HARD_CAP = 30  # seconds, safety ceiling regardless of client request

LANGUAGE_RUNNERS = {
    "python": lambda path: ["python3", path],
    "javascript": lambda path: ["node", path],
    "node": lambda path: ["node", path],
    "go": lambda path: ["go", "run", path],
}

EXTENSIONS = {
    "python": "py",
    "javascript": "js",
    "node": "js",
    "go": "go",
}


def run_job(job: dict) -> dict:
    language = job.get("language", "").lower()
    code = job.get("code", "")
    timeout = min(int(job.get("timeout_s", 10)), JOB_TIMEOUT_HARD_CAP)

    if language not in LANGUAGE_RUNNERS:
        return {"error": f"unsupported language: {language}", "exit_code": -1}

    ext = EXTENSIONS[language]
    src_path = f"/tmp/job.{ext}"
    with open(src_path, "w") as f:
        f.write(code)

    cmd = LANGUAGE_RUNNERS[language](src_path)
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout
        )
        return {
            "stdout": proc.stdout[-100_000:],
            "stderr": proc.stderr[-100_000:],
            "exit_code": proc.returncode,
        }
    except subprocess.TimeoutExpired:
        return {"error": f"timed out after {timeout}s", "exit_code": -1}
    except Exception as e:
        return {"error": str(e), "exit_code": -1}


def main():
    s = socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM)
    s.bind((socket.VMADDR_CID_ANY, LISTEN_PORT))
    s.listen(1)
    print(f"[agent] listening on vsock port {LISTEN_PORT}", file=sys.stderr)

    conn, _ = s.accept()
    try:
        chunks = []
        conn.settimeout(5)
        while True:
            chunk = conn.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
            if chunk.endswith(b"\n"):
                break
        payload = b"".join(chunks).decode("utf-8", errors="replace").strip()
        job = json.loads(payload)
        result = run_job(job)
        conn.sendall((json.dumps(result) + "\n").encode("utf-8"))
    except Exception as e:
        try:
            conn.sendall((json.dumps({"error": str(e), "exit_code": -1}) + "\n").encode())
        except Exception:
            pass
    finally:
        conn.close()
        s.close()


if __name__ == "__main__":
    main()
