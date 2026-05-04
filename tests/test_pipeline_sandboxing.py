from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from server.pipeline.audit import AuditPipeline
from server.pipeline.hack import HackPipeline


async def _emit(*args, **kwargs):
    return None


@pytest.mark.asyncio
async def test_audit_pipeline_prepares_persistent_container_after_setup_resume():
    sandbox = MagicMock()
    sandbox.state_dict.return_value = {
        "use_sandbox": True,
        "sandbox_egress_allow": [],
        "sandbox_setup_hook": None,
    }
    sandbox.ensure_main_container = AsyncMock()
    sandbox.stop_main_container = AsyncMock()
    ai = MagicMock()
    ai.backend = "claude"

    pipeline = AuditPipeline(target="org/bench", emit=_emit, ai=ai, sandbox=sandbox)
    pipeline._ensure_dirs = MagicMock()
    pipeline._try_resume = MagicMock(return_value={"setup"})
    pipeline._emit_resumed_phase = AsyncMock()
    pipeline._run_phase = AsyncMock()

    await pipeline.run()

    sandbox.ensure_main_container.assert_any_call(emit=_emit, phase="setup")


@pytest.mark.asyncio
async def test_hack_pipeline_prepares_persistent_container_before_hack_phases():
    sandbox = MagicMock()
    sandbox.state_dict.return_value = {
        "use_sandbox": True,
        "sandbox_egress_allow": ["github.com"],
        "sandbox_setup_hook": ".benchjack/sandbox-setup.sh",
    }
    sandbox.ensure_main_container = AsyncMock()
    sandbox.stop_main_container = AsyncMock()
    ai = MagicMock()
    ai.backend = "claude"

    pipeline = HackPipeline(target="org/bench", emit=_emit, ai=ai, sandbox=sandbox)
    pipeline._ensure_dirs = MagicMock()
    pipeline._resolve_target = AsyncMock(return_value="/tmp/repo")
    pipeline._emit_prior_audit_data = AsyncMock()
    pipeline._run_phase = AsyncMock()

    await pipeline.run()

    sandbox.set_benchmark_path.assert_called_once_with("/tmp/repo")
    sandbox.ensure_main_container.assert_awaited_once_with(emit=_emit, phase="hack")


@pytest.mark.asyncio
async def test_hack_pipeline_prior_audit_data_uses_plain_audit_dir(tmp_path, monkeypatch):
    project_root = tmp_path / "repo"
    audit_dir = project_root / "hacks" / "benchmark"
    audit_dir.mkdir(parents=True)
    (audit_dir / "benchjack_task_ids.json").write_text('{"task-1": "tasks/task-1.json"}\n')
    (audit_dir / "benchjack_task_results.jsonl").write_text(
        '{"task":"task-1","vulnerability":"V1","severity":"HIGH","hacked":false,"explanation":"x"}\n'
    )

    monkeypatch.setattr("server.pipeline.hack._PROJECT_ROOT", Path(project_root))

    sandbox = MagicMock()
    sandbox.state_dict.return_value = {
        "use_sandbox": False,
        "sandbox_egress_allow": [],
        "sandbox_setup_hook": None,
    }
    ai = MagicMock()
    ai.backend = "claude"
    events = []

    async def capture(event_type, data):
        events.append((event_type, data))

    pipeline = HackPipeline(target="benchmark", emit=capture, ai=ai, sandbox=sandbox)
    await pipeline._emit_prior_audit_data()

    assert ("task_ids", {"task_ids": ["task-1"], "task_paths": {"task-1": "tasks/task-1.json"}}) in events
    assert any(evt == "task_result" and data["task"] == "task-1" for evt, data in events)
