# shellcheck shell=bash
# Development environment for the AI Security Control Plane (Git Bash / bash).
# Usage:  source platform/scripts/dev-env.sh
# Contains no secrets. Secrets live in the env file outside the repo and OneDrive.

if [ -n "${USERPROFILE:-}" ]; then
  _aiscp_home="$(cygpath -u "$USERPROFILE" 2>/dev/null || printf '%s' "$USERPROFILE")"
else
  _aiscp_home="$HOME"
fi

# The Python venv must live outside OneDrive (sync locks and file churn break venvs).
export UV_PROJECT_ENVIRONMENT="$_aiscp_home/.venvs/aiscp"

# Real backend env file (never committed). Respect an explicit override.
if [ -z "${AISCP_ENV_FILE:-}" ]; then
  export AISCP_ENV_FILE="$_aiscp_home/.config/aiscp/backend.env"
fi

export PYTHONUTF8=1

# Docker Desktop CLI may be missing from PATH in older shells.
if [ -n "${LOCALAPPDATA:-}" ]; then
  _aiscp_docker_bin="$(cygpath -u "$LOCALAPPDATA")/Programs/DockerDesktop/resources/bin"
  if [ -d "$_aiscp_docker_bin" ]; then
    case ":$PATH:" in
      *":$_aiscp_docker_bin:"*) ;;
      *) export PATH="$_aiscp_docker_bin:$PATH" ;;
    esac
  fi
  unset _aiscp_docker_bin
fi

unset _aiscp_home
