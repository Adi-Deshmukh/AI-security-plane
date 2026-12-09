"""``aiscp ai-selftest``: run the LLM file analyzer on built-in synthetic snippets.

Uses the stored provider configuration and API key from the configured database, exactly like the
worker (``resolve_ai_runtime``). Prints only non-secret results: provider, model, prompt version,
finding counts and grounded findings. The key is never printed, and error messages are fixed
text (an error class name and HTTP status at most), never exception strings.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Final, TextIO

from aiscp.ai.analyzer import FileAnalysis, FileAnalyzer
from aiscp.ai.client import CallBudget, LLMAuthError, LLMClient, LLMError, build_llm_client
from aiscp.ai.prompt import PROMPT_VERSION
from aiscp.ai.resolve import resolve_ai_runtime
from aiscp.ai.types import AiProviderRuntime, AiStatus, AiUnavailable
from aiscp.core.config import ConfigError, Settings, load_settings
from aiscp.core.db import session_scope
from aiscp.core.scope import DEFAULT_ORGANIZATION_ID, Scope
from aiscp.scanner.engine import PatternRuleEngine
from aiscp.scanner.rules import default_ruleset
from aiscp.scanner.types import Deadline

EXIT_OK: Final = 0
EXIT_LLM_ERROR: Final = 1
EXIT_NOT_CONFIGURED: Final = 2
EXIT_AUTH_FAILED: Final = 3
# The provider answered, but no snippet produced a grounded finding (review WR-10): the snippets
# are deliberately vulnerable, so this is not a successful self-test.
EXIT_NO_DETECTION: Final = 4

_SELFTEST_REPO_ID: Final = uuid.UUID(int=0)


@dataclass(frozen=True, slots=True)
class Snippet:
    path: str
    text: str


SNIPPETS: Final[tuple[Snippet, ...]] = (
    Snippet(
        "selftest/sql_injection.py",
        "import sqlite3\n"
        "\n"
        "def find_user(conn, username):\n"
        '    query = "SELECT * FROM users WHERE name = \'" + username + "\'"\n'
        "    return conn.execute(query).fetchall()\n",
    ),
    Snippet(
        "selftest/eval_injection.js",
        "const express = require('express');\n"
        "const app = express();\n"
        "app.get('/calc', (req, res) => {\n"
        "  const result = eval(req.query.x);\n"
        "  res.send(String(result));\n"
        "});\n",
    ),
    Snippet(
        "selftest/command_injection.py",
        "import subprocess\n"
        "from flask import request\n"
        "\n"
        "def ping():\n"
        "    host = request.args.get('host')\n"
        "    cmd = 'ping -c 1 ' + host\n"
        "    return subprocess.run(cmd, shell=True, capture_output=True).stdout\n",
    ),
)

# Test hook only (monkeypatched in tests); production always uses the real httpx client.
_client_factory: Callable[[AiProviderRuntime, Settings], LLMClient] = build_llm_client

_NOT_RUN_MESSAGES: Final = {
    AiStatus.NOT_CONFIGURED: "AI provider is not configured (set it in Settings > AI provider).",
    AiStatus.KEY_UNDECRYPTABLE: "AI provider is not configured: the stored API key could not be "
    "decrypted with the current key ring.",
}


def _printable(text: str) -> str:
    """Drop control characters from model-written text before it reaches a terminal."""
    return "".join(ch for ch in text if ch.isprintable())


def _analysis_json(snippet: Snippet, analysis: FileAnalysis) -> dict[str, object]:
    return {
        "path": snippet.path,
        "findings_reported": analysis.findings_reported,
        "findings_rejected": analysis.findings_rejected,
        "hints_confirmed": len(analysis.confirmed_hint_ids),
        "hints_rejected": len(analysis.rejected_hint_ids),
        "hints_unanswered": len(analysis.unanswered_hint_ids),
        "findings": [
            {
                "rule_id": f.rule_id,
                "line": f.line,
                "severity": f.severity,
                "title": _printable(f.rule_name),
            }
            for f in analysis.findings
        ],
    }


def run_selftest(*, as_json: bool, out: TextIO, err: TextIO) -> int:
    """Run the self-test and return the process exit code."""
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(str(exc), file=err)
        return EXIT_NOT_CONFIGURED

    scope = Scope(organization_id=DEFAULT_ORGANIZATION_ID, user_id=uuid.UUID(int=0))
    with session_scope(settings) as session:
        resolution = resolve_ai_runtime(session, settings, scope)
    if isinstance(resolution, AiUnavailable):
        print(_NOT_RUN_MESSAGES.get(resolution.status, "AI provider is not configured."), file=err)
        return EXIT_NOT_CONFIGURED

    rules = default_ruleset()
    secret_rules = tuple(r for r in rules if r.is_secret)
    sast_engine = PatternRuleEngine([r for r in rules if not r.is_secret])
    timeout = float(settings.scan_ai_request_timeout_seconds)
    # Per snippet: every attempt plus backoff and the malformed-response retry.
    snippet_budget_seconds = timeout * 2 * (settings.scan_ai_max_retries + 1) + 60.0
    results: list[tuple[Snippet, FileAnalysis]] = []
    try:
        client = _client_factory(resolution, settings)
    except LLMError:
        print("AI provider configuration is invalid (provider or base URL).", file=err)
        return EXIT_LLM_ERROR
    try:
        analyzer = FileAnalyzer(client, secret_rules=secret_rules, min_severity="info")
        for snippet in SNIPPETS:
            deadline = Deadline(time.monotonic() + 60.0, lambda: False)
            matches = sast_engine.scan_text(snippet.path, snippet.text, deadline=deadline).matches
            hints = [(f"h{i + 1}", m) for i, m in enumerate(matches)]
            budget = CallBudget.starting_now(timeout, snippet_budget_seconds)
            analysis = analyzer.analyze(
                _SELFTEST_REPO_ID, snippet.path, snippet.text, hints, budget=budget
            )
            results.append((snippet, analysis))
    except LLMAuthError as exc:
        print(f"AI provider rejected the API key (HTTP {exc.status_code}).", file=err)
        return EXIT_AUTH_FAILED
    except LLMError as exc:
        print(
            f"AI provider request failed ({type(exc).__name__}, HTTP {exc.status_code}).",
            file=err,
        )
        return EXIT_LLM_ERROR
    finally:
        client.close()

    missed = [snippet.path for snippet, analysis in results if not analysis.findings]
    exit_code = EXIT_NO_DETECTION if len(missed) == len(results) else EXIT_OK
    report: dict[str, object] = {
        "provider": resolution.provider,
        "model": resolution.model,
        "prompt_version": PROMPT_VERSION,
        "snippets": [_analysis_json(snippet, analysis) for snippet, analysis in results],
        "snippets_without_findings": missed,
    }
    if as_json:
        print(json.dumps(report, indent=2), file=out)
        if exit_code != EXIT_OK:
            print("No grounded finding in any known-vulnerable snippet.", file=err)
        return exit_code

    print(f"provider: {_printable(resolution.provider)}", file=out)
    print(f"model: {_printable(resolution.model)}", file=out)
    print(f"prompt_version: {PROMPT_VERSION}", file=out)
    for snippet, analysis in results:
        print(
            f"{snippet.path}: {len(analysis.findings)} findings "
            f"(reported {analysis.findings_reported}, grounding-rejected "
            f"{analysis.findings_rejected}; hints confirmed {len(analysis.confirmed_hint_ids)}, "
            f"rejected {len(analysis.rejected_hint_ids)}, "
            f"unanswered {len(analysis.unanswered_hint_ids)})",
            file=out,
        )
        for f in analysis.findings:
            print(
                f"  - {f.rule_id} line {f.line} [{f.severity}] {_printable(f.rule_name)}",
                file=out,
            )
    for path in missed:
        print(f"no grounded finding: {path}", file=out)
    if exit_code != EXIT_OK:
        print("No grounded finding in any known-vulnerable snippet.", file=err)
    return exit_code
