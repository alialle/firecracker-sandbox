# firecracker-sandbox

A lightweight, local, multi-language code sandbox built on [AWS Firecracker](https://firecracker-microvm.github.io/) microVMs.

Each execution request boots a fresh, isolated microVM (~125ms-a few sec cold start),
runs the code inside it via a tiny vsock agent, captures the result, and destroys the VM.
No Docker-in-Docker, no shared kernel with the host process — real hardware-virtualized isolation,
but far lighter than a full VM.

## Why Firecracker over Docker/gVisor here

- **Stronger isolation** than containers/namespaces — untrusted code gets its own kernel.
- **Much lighter than QEMU/VirtualBox** — designed for exactly this (AWS Lambda/Fargate use it).
- **Fast** — sub-second boot with a minimal kernel + rootfs.

## Hard requirement

You need a real Linux host (bare metal, or a cloud VM/instance) with `/dev/kvm` available and
KVM nested virtualization enabled if you're inside a VM already. This will **not** work on:
- macOS or Windows directly
- Docker Desktop
- WSL2 without nested virtualization explicitly enabled (and even then it's flaky)

Cheapest path if you're on a Mac: spin up a small bare-metal or KVM-capable cloud VM
(e.g. an AWS `.metal` instance, a Hetzner/Equinix Metal box, or GCP with nested virt enabled) and
develop there over SSH.

## Architecture

```
                    POST /execute {language, code}
                              │
                              ▼
                    ┌───────────────────┐
                    │  orchestrator/     │  FastAPI host service
                    │  server.py         │
                    └─────────┬─────────┘
                              │ spawns + configures via
                              │ Firecracker's REST API (UDS)
                              ▼
                    ┌───────────────────┐
                    │  firecracker proc   │  one per job
                    │  (microVM)          │
                    │  ┌───────────────┐ │
                    │  │ agent.py       │ │  listens on AF_VSOCK,
                    │  │ (PID 1, guest) │ │  execs code, returns
                    │  └───────────────┘ │  JSON result over vsock
                    └───────────────────┘
                              │ result JSON over vsock UDS
                              ▼
                    response returned, VM torn down
```

## Repo layout

```
scripts/
  setup-host.sh      # installs firecracker + jailer, checks KVM, downloads a guest kernel
  build-rootfs.sh     # builds the multi-language ext4 rootfs image (via Docker)
agent/
  agent.py            # runs INSIDE the microVM as PID 1 — the vsock exec agent
  init.sh              # minimal init that mounts proc/sys and launches the agent
  Dockerfile           # defines the guest filesystem contents (python3/node/go)
orchestrator/
  vm_manager.py        # boots/configures/tears down Firecracker microVMs
  server.py            # FastAPI HTTP front door: POST /execute
  requirements.txt
configs/
  languages.json       # language -> interpreter command mapping used by the agent
  vm-template.json     # default vcpu/mem/boot-args settings
```

## Quickstart (on a KVM-capable Linux host)

```bash
git clone <this repo> && cd firecracker-sandbox

# 1. Install Firecracker + download a guest kernel
sudo ./scripts/setup-host.sh

# 2. Build the multi-language guest rootfs (needs Docker on the host)
./scripts/build-rootfs.sh

# 3. Install the orchestrator's deps and run it
cd orchestrator
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
sudo python3 server.py   # sudo needed for /dev/kvm access unless your user is in the kvm group
```

Then:

```bash
curl -X POST localhost:8000/execute \
  -H 'content-type: application/json' \
  -d '{"language": "python", "code": "print(2 + 2)"}'
```

## Security notes

- Each job gets a **brand-new VM**, run once, then destroyed. No state or filesystem persists
  between jobs — this is what makes it safe for untrusted/LLM-generated code.
- The guest rootfs has **no network device attached** by default (see `vm-template.json`) —
  sandboxed code can't phone home.
- Set `timeout_s` per request; the orchestrator hard-kills the Firecracker process if exceeded.
- For production use, also run Firecracker under `jailer` (chroot + cgroups + seccomp) —
  `setup-host.sh` installs it but `vm_manager.py` currently launches Firecracker directly for
  simplicity. Wiring in jailer is the main next step before trusting this with real untrusted input.

## Performance note / next steps

Cold boot is fast but not free (roughly 150ms-1s depending on host and rootfs size). For
higher throughput, the natural next upgrade is **Firecracker snapshotting**: boot one VM,
snapshot it right after the agent comes up, and resume-from-snapshot for each job instead of
a full cold boot. Not implemented here yet — flagged in `vm_manager.py` as a TODO.

## License

MIT — see `LICENSE`.
