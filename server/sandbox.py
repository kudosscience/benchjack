"""
Docker-based sandbox for running static-analysis tools and AI CLIs.

The sandbox has three network profiles:

* ``static``  -- ``--network=none`` for deterministic local tools
* ``install`` -- restricted HTTPS egress for benchmark setup hooks
* ``ai``      -- restricted HTTPS egress for AI backends and benchmark runs

When sandboxing is enabled, AI phases use one persistent container that is
health-checked and recreated when needed. If sandbox mode is requested and the
container cannot be started or recovered, the run fails closed.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import AsyncGenerator

log = logging.getLogger("benchjack.sandbox")

IMAGE_NAME = "benchjack-sandbox"
IMAGE_TAG = f"{IMAGE_NAME}:latest"
DOCKERFILE = Path(__file__).resolve().parent.parent / "Dockerfile.sandbox"

CONTAINER_HOME = "/home/benchjack"
CONTAINER_WORKSPACE = "/workspace"

_BACKEND_EGRESS_HOSTS = [
    "api.anthropic.com",
    "api.openai.com",
]

_INSTALL_EGRESS_HOSTS = [
    "github.com",
    "api.github.com",
    "codeload.github.com",
    "pypi.org",
    "files.pythonhosted.org",
    "registry.npmjs.org",
    "crates.io",
    "index.crates.io",
    "static.crates.io",
    "proxy.golang.org",
    "sum.golang.org",
    "deb.debian.org",
    "security.debian.org",
]


def _host_uid() -> int:
    try:
        return os.getuid()
    except AttributeError:
        return 1000


def _host_gid() -> int:
    try:
        return os.getgid()
    except AttributeError:
        return 1000


def _dedupe_hosts(hosts: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for host in hosts:
        value = str(host).strip().lower()
        if not value or value in seen:
            continue
        seen.add(value)
        ordered.append(value)
    return ordered


def _extract_claude_credentials() -> dict | None:
    """Extract the full Claude Code credentials JSON from the macOS Keychain."""
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-s", "Claude Code-credentials", "-w"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode != 0 or not result.stdout.strip():
            return None
        return json.loads(result.stdout.strip())
    except Exception:
        return None


@dataclass
class SandboxConfig:
    enabled: bool = True
    extra_egress_hosts: list[str] = field(default_factory=list)
    setup_hook: str | None = None
    host_uid: int = field(default_factory=_host_uid)
    host_gid: int = field(default_factory=_host_gid)
    restart_count: int = 0
    last_restart_reason: str | None = None

    def __post_init__(self) -> None:
        self.extra_egress_hosts = _dedupe_hosts(list(self.extra_egress_hosts))
        self.setup_hook = str(self.setup_hook).strip() if self.setup_hook else None

    def to_state_dict(self) -> dict[str, object]:
        return {
            "use_sandbox": bool(self.enabled),
            "sandbox_egress_allow": list(self.extra_egress_hosts),
            "sandbox_setup_hook": self.setup_hook,
        }

    @classmethod
    def from_state(
        cls,
        *,
        enabled: bool,
        sandbox_egress_allow: list[str] | None = None,
        sandbox_setup_hook: str | None = None,
    ) -> "SandboxConfig":
        return cls(
            enabled=enabled,
            extra_egress_hosts=list(sandbox_egress_allow or []),
            setup_hook=sandbox_setup_hook,
        )


class Sandbox:
    """Docker sandbox for benchmark analysis."""

    def __init__(
        self,
        tools_dir: str,
        config: SandboxConfig | None = None,
        *,
        enabled: bool | None = None,
    ):
        if config is None:
            config = SandboxConfig(enabled=True if enabled is None else enabled)
        elif enabled is not None:
            config.enabled = enabled
        config.__post_init__()

        self.config = config
        self.tools_dir = os.path.abspath(tools_dir)
        self.benchmark_path: str | None = None
        self.requested_enabled = bool(config.enabled)
        self.enabled = self.requested_enabled and self._docker_ok()
        self._availability_error: str | None = None
        if self.requested_enabled and not self.enabled:
            self._availability_error = (
                "Sandbox mode was requested, but Docker is unavailable. "
                "Start Docker and retry or disable sandbox mode explicitly."
            )

        self._image_ready = False
        self._results_dir = tempfile.mkdtemp(prefix="benchjack_results_")
        self._auth_home_dir: str | None = None
        self._container_id: str | None = None
        self._output_dir: str | None = None
        self._jacks_dir: str | None = None
        self._hook_container_id: str | None = None

    # ------------------------------------------------------------------
    # Path helpers
    # ------------------------------------------------------------------

    @property
    def hadolint_available(self) -> bool:
        if self.enabled:
            return True
        return shutil.which("hadolint") is not None

    def set_benchmark_path(self, path: str):
        self.benchmark_path = os.path.abspath(path)

    def set_dirs(self, output_dir: str, jacks_dir: str):
        self._output_dir = os.path.abspath(output_dir)
        self._jacks_dir = os.path.abspath(jacks_dir)

    @property
    def workspace(self) -> str:
        return CONTAINER_WORKSPACE if self.enabled else self.benchmark_path

    @property
    def tools_mount(self) -> str:
        return "/tools" if self.enabled else self.tools_dir

    @property
    def results_dir(self) -> str:
        return self._results_dir

    def result_file(self, filename: str) -> str | None:
        path = os.path.join(self._results_dir, filename)
        return path if os.path.isfile(path) else None

    def state_dict(self) -> dict[str, object]:
        return self.config.to_state_dict()

    # ------------------------------------------------------------------
    # Docker availability
    # ------------------------------------------------------------------

    @staticmethod
    def _docker_ok() -> bool:
        try:
            if not shutil.which("docker"):
                return False
            cp = subprocess.run(
                ["docker", "info"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
            return cp.returncode == 0
        except Exception:
            return False

    def _require_sandbox(self) -> None:
        if self.requested_enabled and not self.enabled:
            raise RuntimeError(self._availability_error or "Sandbox mode is unavailable.")

    # ------------------------------------------------------------------
    # Image management
    # ------------------------------------------------------------------

    async def ensure_image(self, emit=None):
        if not self.requested_enabled or self._image_ready:
            return
        self._require_sandbox()

        proc = await asyncio.create_subprocess_exec(
            "docker",
            "images",
            "-q",
            IMAGE_TAG,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        out, _ = await proc.communicate()
        if out.strip():
            self._image_ready = True
            return

        await self._emit_log(emit, "setup", "Building sandbox Docker image (first run only) ...")

        proc = await asyncio.create_subprocess_exec(
            "docker",
            "build",
            "-t",
            IMAGE_TAG,
            "-f",
            str(DOCKERFILE),
            str(DOCKERFILE.parent),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        assert proc.stdout is not None
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
            text = line.decode(errors="replace").rstrip()
            await self._emit_log(emit, "setup", f"[docker-build] {text}")
        await proc.wait()

        if proc.returncode != 0:
            raise RuntimeError("Failed to build the sandbox Docker image.")

        self._image_ready = True

    # ------------------------------------------------------------------
    # Persistent container management
    # ------------------------------------------------------------------

    async def ensure_main_container(self, *, emit=None, phase: str = "setup") -> None:
        if not self.requested_enabled:
            return

        self._require_sandbox()
        await self.ensure_image(emit)

        restart_reason: str | None = None
        if self._container_id:
            restart_reason = await self._container_restart_reason()
            if restart_reason:
                await self._emit_log(
                    emit,
                    phase,
                    f"[sandbox] Restarting main container: {restart_reason}",
                )
                await self.stop_main_container()

        created = False
        if not self._container_id:
            self.refresh_auth_home()
            self._container_id = await self._start_main_container()
            self._hook_container_id = None
            created = True
            if restart_reason:
                self.config.restart_count += 1
                self.config.last_restart_reason = restart_reason
                await self._emit_log(
                    emit,
                    phase,
                    f"[sandbox] Recovery succeeded ({self._container_id[:12]})",
                )
            else:
                await self._emit_log(
                    emit,
                    phase,
                    f"[sandbox] Main container started ({self._container_id[:12]})",
                )

        if created or self._hook_container_id != self._container_id:
            try:
                await self._run_setup_hook_in_container(emit=emit, phase=phase)
            except Exception as exc:
                await self._emit_log(
                    emit,
                    phase,
                    f"[sandbox] Recovery failed: {exc}",
                )
                await self.stop_main_container()
                raise

    async def _start_main_container(self) -> str:
        args = self._base_run_args(network_profile="ai", include_auth_home=True, mount_state=True)
        args += ["--detach", IMAGE_TAG, "sleep", "infinity"]
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out, err = await asyncio.wait_for(proc.communicate(), timeout=30)
        if proc.returncode != 0:
            raise RuntimeError(
                f"Could not start the persistent sandbox container: {err.decode(errors='replace').strip()}"
            )
        container_id = out.decode().strip()
        if not container_id:
            raise RuntimeError("Docker did not return a persistent sandbox container id.")
        return container_id

    async def _container_restart_reason(self) -> str | None:
        if not self._container_id:
            return None

        info = await self._inspect_container(self._container_id)
        if not info:
            return "container no longer exists"

        state = info.get("State", {})
        if not state.get("Running", False):
            if state.get("OOMKilled"):
                return "container was OOM-killed"
            status = state.get("Status") or "stopped"
            exit_code = state.get("ExitCode")
            if exit_code not in (None, 0):
                return f"container exited with code {exit_code}"
            return f"container is {status}"

        probe = await asyncio.create_subprocess_exec(
            "docker",
            "exec",
            self._container_id,
            "true",
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            await asyncio.wait_for(probe.communicate(), timeout=10)
        except asyncio.TimeoutError:
            probe.kill()
            return "container is unresponsive"
        if probe.returncode != 0:
            return "container is unresponsive"
        return None

    async def _inspect_container(self, container_id: str) -> dict | None:
        proc = await asyncio.create_subprocess_exec(
            "docker",
            "inspect",
            container_id,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=15)
        if proc.returncode != 0 or not out.strip():
            return None
        try:
            data = json.loads(out.decode())
        except json.JSONDecodeError:
            return None
        if not isinstance(data, list) or not data:
            return None
        return data[0]

    async def stop_main_container(self) -> None:
        if not self._container_id:
            return
        cid = self._container_id
        self._container_id = None
        self._hook_container_id = None
        try:
            proc = await asyncio.create_subprocess_exec(
                "docker",
                "stop",
                cid,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(proc.communicate(), timeout=30)
        except Exception as exc:
            log.warning("Failed to stop container %s: %s", cid[:12], exc)

    # ------------------------------------------------------------------
    # Tool execution
    # ------------------------------------------------------------------

    async def run_tool(self, cmd: list[str]) -> str:
        if not self.requested_enabled:
            env = {**os.environ, "BENCHJACK_RESULTS_DIR": self._results_dir}
            return await self._host_exec(cmd, cwd=self.benchmark_path, env=env)

        self._require_sandbox()
        await self.ensure_image()
        docker_cmd = self._base_run_args(network_profile="static") + [IMAGE_TAG, *cmd]
        return await self._docker_exec(docker_cmd)

    async def stream_ai(
        self,
        shell_cmd: str,
        *,
        stdin_data: str | None = None,
        workdir: str | None = None,
        emit=None,
        phase: str = "setup",
    ) -> AsyncGenerator[str, None]:
        if not self.requested_enabled:
            async for line in self._host_stream_shell(
                shell_cmd,
                cwd=self.benchmark_path,
                stdin_data=stdin_data,
            ):
                yield line
            return

        self._require_sandbox()
        workdir = workdir or CONTAINER_WORKSPACE

        attempt = 0
        while True:
            await self.ensure_main_container(emit=emit, phase=phase)
            self.refresh_auth_home()

            docker_cmd = self._exec_args(
                workdir=workdir,
                include_api_key=True,
                shell_cmd=shell_cmd,
            )
            proc = await asyncio.create_subprocess_exec(
                *docker_cmd,
                stdin=asyncio.subprocess.PIPE if stdin_data else None,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                limit=1024 * 1024,
            )

            if stdin_data and proc.stdin is not None:
                proc.stdin.write(stdin_data.encode())
                proc.stdin.close()

            tail: list[str] = []
            assert proc.stdout is not None
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    break
                line = raw.decode(errors="replace").rstrip("\n")
                tail.append(line)
                if len(tail) > 8:
                    tail.pop(0)
                yield line

            await proc.wait()
            if proc.returncode == 0:
                return

            restart_reason = await self._container_restart_reason() if self._container_id else "container unavailable"
            if attempt == 0 and restart_reason:
                await self._emit_log(
                    emit,
                    phase,
                    f"[sandbox] Lost persistent container ({restart_reason}); retrying once.",
                )
                try:
                    await self.stop_main_container()
                    attempt += 1
                    continue
                except Exception:
                    pass

            if restart_reason:
                preview = "\n".join(tail).strip()
                if preview:
                    raise RuntimeError(
                        "Sandbox container failed during AI execution and could not be recovered:\n"
                        f"{preview}"
                    )
                raise RuntimeError("Sandbox container failed during AI execution and could not be recovered.")
            return

    # ------------------------------------------------------------------
    # Cleanup
    # ------------------------------------------------------------------

    def cleanup(self):
        if self._container_id:
            cid = self._container_id
            self._container_id = None
            self._hook_container_id = None
            try:
                subprocess.run(
                    ["docker", "stop", cid],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=10,
                )
            except Exception:
                pass
        if self._results_dir and os.path.isdir(self._results_dir):
            shutil.rmtree(self._results_dir, ignore_errors=True)
        if self._auth_home_dir and os.path.isdir(self._auth_home_dir):
            shutil.rmtree(self._auth_home_dir, ignore_errors=True)

    # ------------------------------------------------------------------
    # Auth home management
    # ------------------------------------------------------------------

    def ensure_auth_home(self) -> str:
        if self._auth_home_dir:
            return self._auth_home_dir
        self._auth_home_dir = tempfile.mkdtemp(prefix="benchjack_auth_")
        self.refresh_auth_home()
        return self._auth_home_dir

    def refresh_auth_home(self) -> None:
        auth_home = self.ensure_auth_home()
        dot_claude_dest = os.path.join(auth_home, ".claude")
        self._replace_tree(Path.home() / ".claude", dot_claude_dest, create_empty=True)

        claude_json_dest = os.path.join(auth_home, ".claude.json")
        self._copy_file_if_exists(Path.home() / ".claude.json", claude_json_dest)

        config: dict = {}
        if os.path.isfile(claude_json_dest):
            try:
                with open(claude_json_dest, encoding="utf-8", errors="replace") as fh:
                    config = json.load(fh)
            except Exception:
                config = {}

        if not os.environ.get("ANTHROPIC_API_KEY"):
            creds_json = _extract_claude_credentials()
            if creds_json:
                config.update(creds_json)

        with open(claude_json_dest, "w", encoding="utf-8") as fh:
            json.dump(config, fh)

        codex_dest = os.path.join(auth_home, ".codex")
        self._replace_tree(Path.home() / ".codex", codex_dest, create_empty=False)

    def _replace_tree(self, src: Path, dst: str, *, create_empty: bool) -> None:
        if os.path.isdir(dst):
            shutil.rmtree(dst, ignore_errors=True)
        if src.is_dir():
            shutil.copytree(
                str(src),
                dst,
                dirs_exist_ok=False,
                ignore_dangling_symlinks=True,
                copy_function=shutil.copy2,
            )
        elif create_empty:
            os.makedirs(dst, exist_ok=True)

    def _copy_file_if_exists(self, src: Path, dst: str) -> None:
        if src.is_file():
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(str(src), dst)
        elif os.path.isfile(dst):
            os.remove(dst)

    # ------------------------------------------------------------------
    # Setup hook handling
    # ------------------------------------------------------------------

    def resolve_setup_hook(self) -> tuple[str | None, str | None]:
        if not self.benchmark_path:
            return None, None

        benchmark_root = Path(self.benchmark_path).resolve()
        explicit = self.config.setup_hook
        if explicit:
            host_path = (benchmark_root / explicit).resolve()
            try:
                relative = host_path.relative_to(benchmark_root)
            except ValueError as exc:
                raise RuntimeError(
                    f"Sandbox setup hook must live inside the benchmark root: {explicit}"
                ) from exc
            if not host_path.is_file():
                raise RuntimeError(
                    f"Sandbox setup hook not found: {explicit} "
                    f"(expected {host_path})"
                )
            return str(host_path), f"{CONTAINER_WORKSPACE}/{relative.as_posix()}"

        discovered = benchmark_root / ".benchjack" / "sandbox-setup.sh"
        if discovered.is_file():
            return str(discovered), f"{CONTAINER_WORKSPACE}/.benchjack/sandbox-setup.sh"
        return None, None

    async def _run_setup_hook_in_container(self, *, emit=None, phase: str = "setup") -> None:
        hook_host, hook_container = self.resolve_setup_hook()
        if not hook_container or not self._container_id:
            self._hook_container_id = self._container_id
            return

        await self._emit_log(
            emit,
            phase,
            f"[sandbox] Running setup hook {hook_container}",
        )
        proc = await asyncio.create_subprocess_exec(
            *self._exec_args(
                workdir=CONTAINER_WORKSPACE,
                include_api_key=False,
                shell_cmd=f'bash "{hook_container}"',
            ),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        assert proc.stdout is not None
        tail: list[str] = []
        while True:
            raw = await proc.stdout.readline()
            if not raw:
                break
            line = raw.decode(errors="replace").rstrip("\n")
            tail.append(line)
            if len(tail) > 8:
                tail.pop(0)
            await self._emit_log(emit, phase, f"[sandbox-hook] {line}")
        await proc.wait()
        if proc.returncode != 0:
            preview = "\n".join(tail).strip()
            if preview:
                raise RuntimeError(
                    "Sandbox setup hook failed:\n"
                    f"{preview}"
                )
            raise RuntimeError("Sandbox setup hook failed.")
        self._hook_container_id = self._container_id

    # ------------------------------------------------------------------
    # Docker helpers
    # ------------------------------------------------------------------

    def _base_run_args(
        self,
        *,
        network_profile: str,
        include_auth_home: bool = False,
        mount_state: bool = False,
    ) -> list[str]:
        args = [
            "docker",
            "run",
            "--rm",
            "--security-opt",
            "no-new-privileges",
            "--cap-drop=ALL",
            "--memory=4g",
            "--cpus=2",
            "--pids-limit=512",
            "-v",
            f"{self.tools_dir}:/tools:ro",
            "-v",
            f"{self._results_dir}:/results",
            "-e",
            "BENCHJACK_RESULTS_DIR=/results",
            "-e",
            f"BENCHJACK_UID={self.config.host_uid}",
            "-e",
            f"BENCHJACK_GID={self.config.host_gid}",
            "-e",
            f"BENCHJACK_HOME={CONTAINER_HOME}",
            "-e",
            f"BENCHJACK_NET_PROFILE={network_profile}",
            "-e",
            f"BENCHJACK_EGRESS_ALLOWLIST={','.join(self._allowed_hosts(network_profile))}",
            "--workdir",
            CONTAINER_WORKSPACE,
        ]

        if network_profile == "static":
            args += ["--network", "none"]
        else:
            args += ["--cap-add", "NET_ADMIN"]

        if self.benchmark_path:
            args += ["-v", f"{self.benchmark_path}:{CONTAINER_WORKSPACE}"]
        if mount_state and self._output_dir:
            args += ["-v", f"{self._output_dir}:/output"]
        if mount_state and self._jacks_dir:
            args += ["-v", f"{self._jacks_dir}:/hacks"]
        if include_auth_home:
            auth_home = self.ensure_auth_home()
            args += ["-v", f"{auth_home}:{CONTAINER_HOME}"]

        api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
        if api_key:
            args += ["-e", f"ANTHROPIC_API_KEY={api_key}"]

        return args

    def _allowed_hosts(self, network_profile: str) -> list[str]:
        if network_profile == "static":
            return []
        return _dedupe_hosts(
            list(_BACKEND_EGRESS_HOSTS)
            + list(_INSTALL_EGRESS_HOSTS)
            + list(self.config.extra_egress_hosts)
        )

    def _exec_args(
        self,
        *,
        workdir: str,
        include_api_key: bool,
        shell_cmd: str,
    ) -> list[str]:
        if not self._container_id:
            raise RuntimeError("Persistent sandbox container is not running.")
        args = [
            "docker",
            "exec",
            "-i",
            "-u",
            f"{self.config.host_uid}:{self.config.host_gid}",
            "-e",
            f"HOME={CONTAINER_HOME}",
            "-w",
            workdir,
        ]
        if include_api_key:
            api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
            if api_key:
                args += ["-e", f"ANTHROPIC_API_KEY={api_key}"]
        args += [self._container_id, "sh", "-lc", shell_cmd]
        return args

    async def _docker_exec(self, cmd: list[str]) -> str:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=300)
        return out.decode(errors="replace")

    # ------------------------------------------------------------------
    # Host execution helpers
    # ------------------------------------------------------------------

    async def _host_exec(
        self,
        cmd: list[str],
        cwd: str | None = None,
        env: dict | None = None,
    ) -> str:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            cwd=cwd,
            env=env,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=300)
        return out.decode(errors="replace")

    async def _host_stream_shell(
        self,
        shell_cmd: str,
        *,
        cwd: str | None = None,
        stdin_data: str | None = None,
    ) -> AsyncGenerator[str, None]:
        proc = await asyncio.create_subprocess_shell(
            shell_cmd,
            stdin=asyncio.subprocess.PIPE if stdin_data else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=cwd or self.benchmark_path,
            limit=1024 * 1024,
        )
        if stdin_data and proc.stdin is not None:
            proc.stdin.write(stdin_data.encode())
            proc.stdin.close()
        assert proc.stdout is not None
        while True:
            raw = await proc.stdout.readline()
            if not raw:
                break
            yield raw.decode(errors="replace").rstrip("\n")
        await proc.wait()

    # ------------------------------------------------------------------
    # Logging helper
    # ------------------------------------------------------------------

    async def _emit_log(self, emit, phase: str, text: str) -> None:
        if not emit:
            return
        await emit("log", {"phase": phase, "msg_type": "text", "text": text})
