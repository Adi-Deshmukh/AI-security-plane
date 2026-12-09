"""Render the GitHub Actions workflow that triggers an incremental scan on each push.

Pure and YAML-safe: both interpolated values are validated against strict character sets, so
neither can close a YAML string, start a GitHub expression (``${{``) or inject shell text. The
workflow never checks out or runs repository code and grants the job no token permissions.
"""

import re
from typing import Final

from pydantic import AnyHttpUrl

WORKFLOW_PATH: Final = ".github/workflows/aiscp-security.yml"
SECRET_NAME: Final = "AISCP_TRIGGER_TOKEN"  # noqa: S105  (a secret *name*, not a value)
PUSH_PATH: Final = "/api/v1/ci/push"

_BRANCH_RE: Final = re.compile(r"[A-Za-z0-9._/-]{1,200}")
# scheme://host[:port] only; IPv6 literals are not supported for the public URL.
_BASE_URL_RE: Final = re.compile(r"https?://[A-Za-z0-9.-]{1,253}(:[0-9]{1,5})?")


class WorkflowRenderError(ValueError):
    """The branch or URL cannot be embedded safely; the message never quotes the value."""


_TEMPLATE: Final = """\
# Managed by AI Security Control Plane. Triggers an incremental security scan on each push.
name: AI Security Control Plane
on:
  push:
    branches: ["{branch}"]
permissions: {{}}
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
          AISCP_TRIGGER_TOKEN: ${{{{ secrets.{secret} }}}}
          AISCP_URL: "{url}"
          BEFORE: ${{{{ github.event.before }}}}
          AFTER: ${{{{ github.sha }}}}
        run: |
          if [ -z "$AISCP_TRIGGER_TOKEN" ]; then
            echo "::error::AISCP_TRIGGER_TOKEN secret is missing; reinstall push scans."
            exit 1
          fi
          curl --fail-with-body --silent --show-error --max-time 30 --retry 3 --retry-connrefused \\
            -X POST "$AISCP_URL" \\
            -H "Authorization: Bearer $AISCP_TRIGGER_TOKEN" \\
            -H "Content-Type: application/json" \\
            -d "{{\\"before\\":\\"$BEFORE\\",\\"after\\":\\"$AFTER\\",\\"ref\\":\\"$GITHUB_REF\\"}}"
"""


def is_supported_branch(branch: str) -> bool:
    return _BRANCH_RE.fullmatch(branch) is not None and ".." not in branch


def push_url(public_base_url: AnyHttpUrl) -> str:
    base = str(public_base_url).rstrip("/")
    if _BASE_URL_RE.fullmatch(base) is None:
        raise WorkflowRenderError("The public base URL cannot be embedded in the workflow.")
    return f"{base}{PUSH_PATH}"


def render_workflow(public_base_url: AnyHttpUrl, default_branch: str) -> str:
    """Return the workflow YAML; raises WorkflowRenderError for unsafe values."""
    if not is_supported_branch(default_branch):
        raise WorkflowRenderError("The default branch name cannot be embedded in the workflow.")
    return _TEMPLATE.format(
        branch=default_branch, url=push_url(public_base_url), secret=SECRET_NAME
    )
