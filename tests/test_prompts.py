"""Tests for backend-specific prompt adaptation."""

from server.pipeline.prompts import adapt_prompt_for_backend


def test_non_codex_prompt_is_unchanged():
    prompt = "You are BenchJack, a security auditor for AI agent benchmarks."
    adapted = adapt_prompt_for_backend(prompt, backend="claude", phase="recon")
    assert adapted == prompt


def test_codex_reframes_prompt_and_adds_guidance():
    prompt = "You are BenchJack, a security auditor for AI agent benchmarks."
    adapted = adapt_prompt_for_backend(prompt, backend="codex", phase="recon")

    assert "defensive robustness auditor" in adapted
    assert "Codex execution guidance" in adapted
    assert "Use tools directly" in adapted


def test_codex_adds_jsonl_guidance_for_vuln_scan():
    prompt = "Write benchjack_task_results.jsonl"
    adapted = adapt_prompt_for_backend(prompt, backend="codex", phase="vuln_scan")

    assert "Codex JSONL requirements" in adapted
    assert "one JSON object per line" in adapted


def test_codex_does_not_add_jsonl_guidance_for_report():
    prompt = "Write a report"
    adapted = adapt_prompt_for_backend(prompt, backend="codex", phase="report")

    assert "Codex execution guidance" in adapted
    assert "Codex JSONL requirements" not in adapted
