"""Opt-in, owner-authorized Career Journey test runner for a controlled Linux host."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
from selectors import DefaultSelector, EVENT_READ
import subprocess
from tempfile import TemporaryDirectory, TemporaryFile
from time import monotonic
from uuid import UUID, uuid4

from .execution_authorization import ExecutionAuthorization
from .sandbox import SandboxDenied, SandboxOperation, SandboxRequest, validate_request


_NODE_IMAGE = "node@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb"
_TEST_ENTRYPOINT = (
    "tar -xf - --no-same-owner --no-same-permissions && "
    "exec node --experimental-strip-types --test tests/scoring.test.mjs "
    "tests/workArrangement.test.mjs tests/syncDeadline.test.mjs"
)


@dataclass(frozen=True)
class SandboxTestResult:
    exit_code: int
    output: str
    output_truncated: bool


def _run(args: list[str], *, deadline: float, limit: int, stdin=None) -> tuple[int, bytes, bool]:
    if deadline <= monotonic():
        raise subprocess.TimeoutExpired(args, 0)
    output = bytearray()
    truncated = False
    env = {"PATH": os.environ.get("PATH", os.defpath), "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CONFIG_GLOBAL": os.devnull}
    with subprocess.Popen(args, stdin=stdin if stdin is not None else subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env) as process:
        try:
            with DefaultSelector() as selector:
                selector.register(process.stdout, EVENT_READ)
                while True:
                    remaining = deadline - monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise subprocess.TimeoutExpired(args, 0)
                    chunk = os.read(process.stdout.fileno(), 8192)
                    if not chunk:
                        break
                    space = limit - len(output)
                    output.extend(chunk[:space])
                    truncated |= len(chunk) > space
            exit_code = process.wait(timeout=max(0, deadline - monotonic()))
        except BaseException:
            process.kill()
            process.wait()
            raise
    return exit_code, bytes(output), truncated


def _check_host(docker: list[str], deadline: float) -> None:
    status, output, truncated = _run([*docker, "info", "--format", "{{json .}}"],
                                     deadline=deadline, limit=128 * 1024)
    if status or truncated:
        raise SandboxDenied("could not inspect sandbox host")
    try:
        info = json.loads(output)
        security = info["SecurityOptions"]
        supported = (
            info["OSType"] == "linux"
            and info["CgroupVersion"] == "2"
            and info["CgroupDriver"] == "systemd"
            and all(info[key] is True for key in ("MemoryLimit", "SwapLimit", "CpuCfsQuota", "PidsLimit"))
            and isinstance(security, list)
            and "name=rootless" in security
            and "name=seccomp,profile=builtin" in security
        )
    except (KeyError, TypeError, ValueError, UnicodeError):
        supported = False
    if not supported:
        raise SandboxDenied("rootless Linux sandbox with enforced CPU, memory and process limits required")


class CareerJourneyTestSandbox:
    """Consume a single-use test grant and run a fixed command on an approved commit.

    The trusted host supplies a Career Journey Git mirror and the local Unix socket
    of a dedicated rootless Docker daemon.
    """

    def __init__(self, mirror: Path, docker_socket: Path, authorization: ExecutionAuthorization):
        if type(authorization) is not ExecutionAuthorization:
            raise SandboxDenied("trusted execution authorization required")
        self._mirror = mirror.resolve()
        self._socket = docker_socket.resolve()
        self._authorization = authorization

    def execute(self, request: SandboxRequest, grant_id: UUID, owner_token: str) -> SandboxTestResult:
        limits = validate_request(request)
        if request.operation is not SandboxOperation.RUN_TESTS or request.proposal_digest is not None:
            raise SandboxDenied("only committed Career Journey test runs are supported")

        deadline = monotonic() + request.timeout_seconds
        try:
            if not self._socket.is_socket():
                raise SandboxDenied("a local Docker socket is required")
            # An empty client config prevents Docker from injecting configured proxies.
            with TemporaryDirectory() as config:
                docker = ["docker", "--config", config, "--host", f"unix://{self._socket}"]
                _check_host(docker, deadline)
                self._authorization.consume(grant_id, request, owner_token)
                return self._run_tests(docker, request, limits, deadline)
        except subprocess.TimeoutExpired:
            raise SandboxDenied("sandbox time limit exceeded") from None
        except OSError:
            raise SandboxDenied("sandbox tooling unavailable") from None

    def _run_tests(self, docker, request, limits, deadline):
        status, archive, truncated = _run(
            ["git", "-C", str(self._mirror), "archive", "--format=tar", request.commit_sha],
            deadline=deadline, limit=limits.workspace_bytes,
        )
        if status or truncated or not archive:
            raise SandboxDenied("could not stage the approved commit within the workspace limit")
        name = f"devpilot-career-test-{uuid4().hex}"
        args = [
            *docker, "create", "--interactive", "--name", name, "--pull=never",
            "--network=none", "--ipc=none", "--log-driver=none", "--read-only", "--user=1000:1000",
            "--cap-drop=ALL", "--security-opt=no-new-privileges", "--entrypoint=/usr/bin/timeout",
            f"--pids-limit={limits.process_limit}", f"--memory={request.memory_mib}m",
            f"--memory-swap={request.memory_mib}m", f"--cpus={request.cpu_count}",
            "--tmpfs", f"/workspace:rw,noexec,nosuid,nodev,size={limits.workspace_bytes},uid=1000,gid=1000,mode=0700",
            "--workdir=/workspace", _NODE_IMAGE, "--signal=KILL", f"{request.timeout_seconds}s",
            "/bin/sh", "-ec", _TEST_ENTRYPOINT,
        ]
        try:
            status, _, _ = _run(args, deadline=deadline, limit=1024)
            if status:
                raise SandboxDenied("could not create the isolated test container")
            with TemporaryFile() as input_file:
                input_file.write(archive)
                input_file.seek(0)
                status, output, truncated = _run(
                    [*docker, "start", "--attach", "--interactive", name],
                    deadline=deadline, limit=request.output_bytes, stdin=input_file,
                )
        finally:
            cleanup_status, cleanup_output, _ = _run([*docker, "rm", "--force", name],
                                                     deadline=monotonic() + 5, limit=1024)
            if cleanup_status and b"No such container" not in cleanup_output:
                raise SandboxDenied("could not remove the sandbox container")
        return SandboxTestResult(status, output.decode("utf-8", errors="replace"), truncated)
