"""Run external scientific tools, reproducibly, without importing them.

THE PATTERN. Docking, folding, annotation, molecular dynamics and every other
heavy tool arrives this way: as a pinned container that is *invoked*, never
imported. Copy this module's approach rather than adding a Python dependency
for a tool that has brutal, conflicting native requirements -- which describes
almost every tool in bioinformatics.

Why containers and not conda:
    docs/03-stack.md. A conda environment is not reproducible across years;
    an image digest is. A result that cannot be reproduced is not a result.

Runtime order, and why:
    1. A native binary on PATH. University clusters install tools as modules,
       and a researcher who already has `vina` should not be made to install
       Docker to use it.
    2. Apptainer or Singularity. What HPC centres actually permit, because
       they do not require a root daemon.
    3. Docker or Podman. What a laptop has.

If none is available the job is not attempted. The caller receives a result
with `ran: False` and instructions, because a stack trace helps nobody and
the node is explicitly designed to be useful without any of this installed.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from pathlib import Path

#: Container runtimes we can drive, in order of preference.
CONTAINER_RUNTIMES = ("apptainer", "singularity", "docker", "podman")

#: Runtimes that take `docker://` URIs and bind mounts with --bind.
_HPC_RUNTIMES = ("apptainer", "singularity")


def detect_runtime() -> str | None:
    """Return the best available container runtime, or None.

    Presence on PATH is not the same as working: Docker is commonly installed
    with its daemon stopped. For docker and podman we therefore ask the
    daemon, and fall through to the next option if it does not answer.
    """
    for name in CONTAINER_RUNTIMES:
        if not shutil.which(name):
            continue
        if name in ("docker", "podman"):
            try:
                subprocess.run(
                    [name, "info"], capture_output=True, timeout=10, check=True
                )
            except (subprocess.SubprocessError, OSError):
                continue  # installed but not running
        return name
    return None


def capability() -> dict:
    """Report what this machine can run, for display and for tool output.

    Returned to callers verbatim when a job cannot run, so a user sees what
    is missing and what to do, rather than a failure.
    """
    runtime = detect_runtime()
    return {
        "container_runtime": runtime,
        "native_tools": {
            name: shutil.which(name)
            for name in ("vina", "obabel", "smina", "gnina")
            if shutil.which(name)
        },
        "can_run_containers": runtime is not None,
        "hint": (
            None
            if runtime
            else "No container runtime found. Install Docker Desktop "
            "(laptop) or Apptainer (HPC), or install the tool natively. "
            "The rest of the node works without either."
        ),
    }


def _command(
    runtime: str, image: str, args: list[str], mounts: dict[Path, str], workdir: str
) -> list[str]:
    """Build the argv for one containerised invocation.

    Separated from run() so it can be asserted in tests on a machine with no
    container runtime at all -- which is most machines, and was the machine
    this was written on.

    Args:
        runtime: a name from CONTAINER_RUNTIMES.
        image: image reference, ideally pinned by @sha256: digest.
        args: the command and its arguments, inside the container.
        mounts: {host path: container path}.
        workdir: working directory inside the container.

    """
    if runtime in _HPC_RUNTIMES:
        cmd = [runtime, "exec"]
        for host, guest in mounts.items():
            cmd += ["--bind", f"{host}:{guest}"]
        cmd += ["--pwd", workdir, f"docker://{image}"]
        return cmd + args

    # --init is not optional. Many BioContainers images launch the tool
    # through a shell wrapper that forks the real binary and waits. Without
    # an init process that wrapper becomes PID 1, which does not reap its
    # children, so the finished binary stays a zombie and the container
    # hangs until the timeout fires. Observed with autodock-vina: ten
    # minutes of apparent work and no output, versus 22 seconds with --init.
    # The hang looks exactly like a slow computation, which is why it is
    # worth a comment this long.
    cmd = [runtime, "run", "--rm", "--init"]
    for host, guest in mounts.items():
        cmd += ["-v", f"{host}:{guest}"]
    cmd += ["-w", workdir, image]
    return cmd + args


def run(
    args: list[str],
    image: str | None = None,
    native: str | None = None,
    mounts: dict[Path, str] | None = None,
    workdir: str = "/work",
    timeout: int = 3600,
) -> dict:
    """Execute a tool natively or in a container, and report what happened.

    Args:
        args: the command and arguments. args[0] is the program.
        image: container image to fall back to, pinned by digest if possible.
        native: name of the binary to prefer if it is on PATH. Defaults to
            args[0].
        mounts: {host path: container path}, ignored when running natively.
        workdir: working directory inside the container.
        timeout: seconds before the job is killed.

    Returns:
        A dict with `ran`, and when it ran: exit_code, stdout, stderr,
        seconds, and `via` naming how it was executed. When it did not run,
        `reason` and `capability` explain what is missing. Never raises for
        an absent runtime or a non-zero exit -- both are results.

    """
    mounts = mounts or {}
    program = native or args[0]

    if shutil.which(program):
        argv, via = [shutil.which(program), *args[1:]], f"native:{program}"
    elif image:
        runtime = detect_runtime()
        if not runtime:
            return {
                "ran": False,
                "reason": f"{program} is not installed and no container "
                f"runtime is available to run {image}",
                "capability": capability(),
            }
        argv, via = (
            _command(runtime, image, args, mounts, workdir),
            f"{runtime}:{image}",
        )
    else:
        return {
            "ran": False,
            "reason": f"{program} is not on PATH and no image was given",
            "capability": capability(),
        }

    started = time.monotonic()
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {
            "ran": True,
            "via": via,
            "exit_code": None,
            "timed_out": True,
            "seconds": timeout,
            "reason": f"killed after {timeout}s. Raise the timeout, or "
            f"reduce the work (fewer poses, smaller box).",
        }
    except OSError as exc:
        return {
            "ran": False,
            "reason": f"could not start {program}: {exc}",
            "capability": capability(),
        }

    return {
        "ran": True,
        "via": via,
        "exit_code": proc.returncode,
        "ok": proc.returncode == 0,
        "stdout": proc.stdout,
        # Truncated: scientific tools emit megabytes of warnings, and an
        # agent that pulls all of it into context stops being able to reason.
        "stderr": proc.stderr[-4000:],
        "seconds": round(time.monotonic() - started, 2),
        "argv": argv,
    }
