"""Run the locked Gmsh/CalculiX worker in the isolated local Linux environment."""

import argparse
import json
from pathlib import Path
import signal
import subprocess
import sys
import uuid


MACHINE = "podman-machine-default"
VOLUME = "structure-design-solvers-20261018"
IMAGE = "docker.io/library/debian@sha256:a4672c0cb26fbdde88e38fa2dfb6c681942306680e41e4378b28770b6e79ee91"
ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts" / "solvers"


def call(args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    args = parser.parse_args()
    workdir = args.workdir.resolve(strict=True)
    if not workdir.is_dir() or not (workdir / "input.json").is_file() or not (workdir / "static-part.step").is_file():
        raise ValueError("Static analysis work directory is incomplete")

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    machine_state = json.loads(subprocess.check_output(["podman", "machine", "list", "--format", "json"], text=True))
    state = next((item for item in machine_state if item.get("Name") == MACHINE), None)
    if state is None:
        raise RuntimeError(f"Required Podman machine is not initialized: {MACHINE}")
    started_here = not state.get("Running", False)
    container = f"sd-static-{uuid.uuid4().hex[:20]}"
    try:
        if started_here:
            call(["podman", "machine", "start", MACHINE])
        call(["podman", "volume", "exists", VOLUME], capture_output=True)
        call(["podman", "image", "exists", IMAGE], capture_output=True)
        command = [
            "podman", "run", "--rm", "--name", container, "--platform", "linux/amd64",
            "--network", "none", "--cpus", "2", "--memory", "1536m",
            "--read-only", "--tmpfs", "/tmp:rw,noexec,nosuid,size=128m",
            "-e", "HOME=/tmp", "-e", "PYTHONDONTWRITEBYTECODE=1",
            "-e", "OMP_NUM_THREADS=1", "-e", "OPENBLAS_NUM_THREADS=1",
            "-e", "CUDA_VISIBLE_DEVICES=", "-e", "NVIDIA_VISIBLE_DEVICES=void",
            "-e", "LD_LIBRARY_PATH=/solver/calculix/lib:/solver/gmsh-native/lib",
            "-v", f"{VOLUME}:/solver:ro", "-v", f"{workdir}:/run:rw",
            "-v", f"{SCRIPTS}:/scripts:ro", IMAGE,
            "/solver/gmsh/bin/python", "/scripts/static_analysis_worker.py",
            "--input", "/run/input.json", "--output", "/run/output",
            "--ccx", "/solver/calculix/bin/ccx",
        ]
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=120, check=False)
        except subprocess.TimeoutExpired:
            subprocess.run(["podman", "stop", "--time", "5", container], capture_output=True, timeout=10)
            print("Static worker timed out after 120 seconds", file=sys.stderr)
            return 124
        if result.stdout:
            print(result.stdout[-2_000:])
        if result.stderr:
            print(result.stderr[-2_000:], file=sys.stderr)
        return result.returncode
    finally:
        subprocess.run(["podman", "stop", "--time", "5", container], capture_output=True, timeout=10)
        if started_here:
            subprocess.run(["podman", "machine", "stop", MACHINE], capture_output=True, timeout=30)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, subprocess.SubprocessError, json.JSONDecodeError) as error:
        print(f"Static runtime unavailable: {error}", file=sys.stderr)
        sys.exit(2)
