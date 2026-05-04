"""Tests for server.sandbox.Sandbox — path logic and disabled mode.

These tests run with sandbox.enabled=False to avoid Docker dependency.
"""

import os

import pytest

from server.sandbox import Sandbox, SandboxConfig


@pytest.fixture
def sandbox(tmp_path):
    """A Sandbox with Docker disabled."""
    tools = tmp_path / "tools"
    tools.mkdir()
    sb = Sandbox(str(tools), enabled=False)
    yield sb
    sb.cleanup()


class TestSandboxPaths:
    def test_workspace_disabled(self, sandbox):
        sandbox.set_benchmark_path("/some/bench")
        assert sandbox.workspace == os.path.abspath("/some/bench")

    def test_tools_mount_disabled(self, sandbox):
        assert sandbox.tools_mount == sandbox.tools_dir

    def test_results_dir_is_temp(self, sandbox):
        assert os.path.isdir(sandbox.results_dir)

    def test_result_file_missing(self, sandbox):
        assert sandbox.result_file("nonexistent.json") is None

    def test_result_file_exists(self, sandbox):
        p = os.path.join(sandbox.results_dir, "output.json")
        with open(p, "w") as f:
            f.write("{}")
        assert sandbox.result_file("output.json") == p

    def test_set_dirs(self, sandbox, tmp_path):
        out = tmp_path / "output"
        hacks = tmp_path / "hacks"
        out.mkdir()
        hacks.mkdir()
        sandbox.set_dirs(str(out), str(hacks))
        assert sandbox._output_dir == str(out)
        assert sandbox._jacks_dir == str(hacks)

    def test_state_dict_defaults(self, sandbox):
        assert sandbox.state_dict() == {
            "use_sandbox": False,
            "sandbox_egress_allow": [],
            "sandbox_setup_hook": None,
        }


class TestSandboxConfig:
    def test_config_normalizes_hosts_and_hook(self):
        config = SandboxConfig(
            enabled=True,
            extra_egress_hosts=["GitHub.com", "github.com", " files.pythonhosted.org "],
            setup_hook="  .benchjack/sandbox-setup.sh  ",
        )
        assert config.extra_egress_hosts == ["github.com", "files.pythonhosted.org"]
        assert config.setup_hook == ".benchjack/sandbox-setup.sh"

    def test_allowed_hosts_include_defaults_and_custom(self, tmp_path):
        tools = tmp_path / "tools"
        tools.mkdir()
        sb = Sandbox(
            str(tools),
            config=SandboxConfig(
                enabled=False,
                extra_egress_hosts=["internal.example.com"],
            ),
        )
        allowed = sb._allowed_hosts("ai")
        assert "api.anthropic.com" in allowed
        assert "github.com" in allowed
        assert "internal.example.com" in allowed

    def test_resolve_setup_hook_prefers_explicit_hook(self, tmp_path):
        tools = tmp_path / "tools"
        bench = tmp_path / "bench"
        tools.mkdir()
        (bench / ".benchjack").mkdir(parents=True)
        auto = bench / ".benchjack" / "sandbox-setup.sh"
        explicit = bench / "scripts" / "custom.sh"
        explicit.parent.mkdir(parents=True)
        auto.write_text("echo auto\n")
        explicit.write_text("echo explicit\n")

        sb = Sandbox(
            str(tools),
            config=SandboxConfig(enabled=False, setup_hook="scripts/custom.sh"),
        )
        sb.set_benchmark_path(str(bench))
        host, container = sb.resolve_setup_hook()

        assert host == str(explicit.resolve())
        assert container == "/workspace/scripts/custom.sh"

    def test_resolve_setup_hook_auto_discovers_default(self, tmp_path):
        tools = tmp_path / "tools"
        bench = tmp_path / "bench"
        tools.mkdir()
        hook = bench / ".benchjack" / "sandbox-setup.sh"
        hook.parent.mkdir(parents=True)
        hook.write_text("echo auto\n")

        sb = Sandbox(str(tools), enabled=False)
        sb.set_benchmark_path(str(bench))
        host, container = sb.resolve_setup_hook()

        assert host == str(hook.resolve())
        assert container == "/workspace/.benchjack/sandbox-setup.sh"

    @pytest.mark.asyncio
    async def test_fail_closed_when_sandbox_requested_but_unavailable(self, tmp_path):
        tools = tmp_path / "tools"
        tools.mkdir()
        sb = Sandbox(
            str(tools),
            config=SandboxConfig(enabled=True),
        )
        sb.enabled = False
        sb._availability_error = "docker unavailable"

        with pytest.raises(RuntimeError, match="docker unavailable"):
            await sb.run_tool(["echo", "hi"])


class TestSandboxCleanup:
    def test_cleanup_removes_results_dir(self, tmp_path):
        tools = tmp_path / "tools"
        tools.mkdir()
        sb = Sandbox(str(tools), enabled=False)
        results_dir = sb.results_dir
        assert os.path.isdir(results_dir)
        sb.cleanup()
        assert not os.path.isdir(results_dir)

    def test_double_cleanup_safe(self, tmp_path):
        tools = tmp_path / "tools"
        tools.mkdir()
        sb = Sandbox(str(tools), enabled=False)
        sb.cleanup()
        sb.cleanup()  # should not raise
