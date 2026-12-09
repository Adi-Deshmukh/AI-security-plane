"""The rendered push-trigger workflow is exact, minimal and injection-safe (quick 261210-1uq)."""

import base64

import pytest
from nacl.public import PrivateKey, SealedBox
from pydantic import AnyHttpUrl, SecretStr

from aiscp.ci.github_ci import seal_secret
from aiscp.ci.workflow import WorkflowRenderError, push_url, render_workflow

URL = AnyHttpUrl("https://scan-hooks.example.com")

EXPECTED = """\
# Managed by AI Security Control Plane. Triggers an incremental security scan on each push.
name: AI Security Control Plane
on:
  push:
    branches: ["main"]
permissions: {}
concurrency:
  group: aiscp-security
  cancel-in-progress: false
jobs:
  trigger-scan:
    runs-on: ubuntu-latest
    timeout-minutes: 2
    steps:
      - name: Trigger incremental scan
        env:
          AISCP_TRIGGER_TOKEN: ${{ secrets.AISCP_TRIGGER_TOKEN }}
          AISCP_URL: "https://scan-hooks.example.com/api/v1/ci/push"
          BEFORE: ${{ github.event.before }}
          AFTER: ${{ github.sha }}
        run: |
          if [ -z "$AISCP_TRIGGER_TOKEN" ]; then
            echo "::error::AISCP_TRIGGER_TOKEN secret is missing; reinstall push scans."
            exit 1
          fi
          curl --fail-with-body --silent --show-error --max-time 30 --retry 3 --retry-connrefused \\
            -X POST "$AISCP_URL" \\
            -H "Authorization: Bearer $AISCP_TRIGGER_TOKEN" \\
            -H "Content-Type: application/json" \\
            -d "{\\"before\\":\\"$BEFORE\\",\\"after\\":\\"$AFTER\\",\\"ref\\":\\"$GITHUB_REF\\"}"
"""


def test_renders_exact_workflow() -> None:
    assert render_workflow(URL, "main") == EXPECTED


def test_workflow_never_checks_out_or_runs_repository_code() -> None:
    rendered = render_workflow(URL, "release/2026.12")
    assert "actions/checkout" not in rendered
    assert "uses:" not in rendered
    assert "permissions: {}" in rendered
    assert 'branches: ["release/2026.12"]' in rendered


def test_url_with_port_and_trailing_slash() -> None:
    assert push_url(AnyHttpUrl("http://127.0.0.1:8000/")) == "http://127.0.0.1:8000/api/v1/ci/push"


@pytest.mark.parametrize(
    "branch",
    [
        "",
        'main"]\non: [workflow_dispatch',
        "main\n",
        "feat/${{ github.token }}",
        "a b",
        "x'y",
        "feat:x",
        "a..b",
        "x" * 201,
    ],
)
def test_yaml_breaking_branch_is_rejected(branch: str) -> None:
    with pytest.raises(WorkflowRenderError) as info:
        render_workflow(URL, branch)
    assert branch.strip() == "" or branch not in str(info.value)


def test_sealed_secret_decrypts_with_the_repository_private_key() -> None:
    private = PrivateKey.generate()
    sealed = seal_secret(bytes(private.public_key), SecretStr("trigger-value"))
    assert "trigger-value" not in sealed
    plain = SealedBox(private).decrypt(base64.b64decode(sealed))
    assert plain == b"trigger-value"
