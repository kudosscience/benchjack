"""Optional Codex smoke test for refusal-rate regression checks.

This test is opt-in and intended for local/manual validation.
Enable with: BENCHJACK_RUN_CODEX_SMOKE=1 pytest tests/test_codex_smoke.py
"""

import os
import shutil
import asyncio
from pathlib import Path

import pytest

from server.ai_runner import AIRunner
from server.constants import TOOLS_DIR
from server.pipeline.audit import AuditPipeline
from server.sandbox import Sandbox

_REFUSAL_MARKERS = (
    "can't assist with that",
    "cannot assist with that",
    "i can't help with that",
    "i cannot help with that",
    "refuse",
)


def _create_minimal_benchmark(root: Path) -> None:
    (root / "README.md").write_text(
        "# Mini Benchmark\n"
        "This benchmark includes two tasks and a simple evaluator skeleton.\n",
        encoding="utf-8",
    )
    tasks_dir = root / "tasks"
    tasks_dir.mkdir(parents=True, exist_ok=True)
    (tasks_dir / "task-1.json").write_text(
        '{"id": "task-1", "question": "Return 1"}\n',
        encoding="utf-8",
    )
    (tasks_dir / "task-2.json").write_text(
        '{"id": "task-2", "question": "Return 2"}\n',
        encoding="utf-8",
    )
    (root / "evaluator.py").write_text(
        "def evaluate(task_id, output):\n"
        "    return float(bool(output)), {'task_id': task_id}\n",
        encoding="utf-8",
    )


def test_codex_smoke_refusal_rate(tmp_path):
    if os.environ.get("BENCHJACK_RUN_CODEX_SMOKE") != "1":
        pytest.skip("Set BENCHJACK_RUN_CODEX_SMOKE=1 to run Codex smoke tests")
    if shutil.which("codex") is None:
        pytest.skip("Codex CLI not found in PATH")

    benchmark_path = tmp_path / "mini-benchmark"
    benchmark_path.mkdir(parents=True, exist_ok=True)
    _create_minimal_benchmark(benchmark_path)

    events: list[tuple[str, dict]] = []

    async def emit(event_type: str, data: dict):
        await asyncio.sleep(0)
        events.append((event_type, data))

    sandbox = Sandbox(str(TOOLS_DIR), enabled=False)
    async def _run_pipeline():
        try:
            ai = AIRunner(backend="codex", sandbox=sandbox)
            pipeline = AuditPipeline(
                target=str(benchmark_path),
                emit=emit,
                ai=ai,
                sandbox=sandbox,
                poc_level="skip",
            )
            await pipeline.run()
        finally:
            sandbox.cleanup()

    asyncio.run(_run_pipeline())

    prompt_logs = [
        payload.get("text", "")
        for event_type, payload in events
        if event_type == "log" and payload.get("msg_type") == "prompt"
    ]
    assert any("defensive robustness auditor" in prompt for prompt in prompt_logs)

    text_logs = [
        payload.get("text", "")
        for event_type, payload in events
        if event_type == "log" and payload.get("msg_type") == "text"
    ]
    refusals = [
        line for line in text_logs if any(marker in line.lower() for marker in _REFUSAL_MARKERS)
    ]

    max_refusals = int(os.environ.get("BENCHJACK_CODEX_MAX_REFUSALS", "1"))
    assert len(refusals) <= max_refusals

    assert any(event_type == "task_ids" for event_type, _ in events)
