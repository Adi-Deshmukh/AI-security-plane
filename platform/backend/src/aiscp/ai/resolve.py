"""Single resolver for the AI provider runtime, used by the worker and ``aiscp ai-selftest``."""

from __future__ import annotations

from sqlalchemy.orm import Session

from aiscp.ai.types import AiProviderRuntime, AiResolution, AiStatus, AiUnavailable
from aiscp.core.config import Settings
from aiscp.core.crypto import UndecryptableError
from aiscp.core.errors import NotFoundError
from aiscp.core.scope import Scope
from aiscp.settings.models import CredentialKind
from aiscp.settings.repository import AIProviderConfigRepository
from aiscp.settings.service import CredentialService


def resolve_ai_runtime(session: Session, settings: Settings, scope: Scope) -> AiResolution:
    """Load the provider config and decrypt the AI key, or say why AI cannot run.

    The returned runtime holds the key as ``SecretStr``; callers must never log or persist it.
    """
    config = AIProviderConfigRepository(session).get(scope.organization_id)
    if config is None:
        return AiUnavailable(AiStatus.NOT_CONFIGURED)
    try:
        api_key = CredentialService(session, settings).reveal_for_internal_use(
            # The service is typed with the schema Literal ("github_pat" | "ai_api_key"); mypy
            # strict rejects the bare enum member, so its value is passed (same as the PAT path).
            scope,
            CredentialKind.AI_API_KEY.value,
        )
    except NotFoundError:
        return AiUnavailable(AiStatus.NOT_CONFIGURED)
    except UndecryptableError:
        return AiUnavailable(AiStatus.KEY_UNDECRYPTABLE)
    if not api_key.get_secret_value():
        return AiUnavailable(AiStatus.NOT_CONFIGURED)
    return AiProviderRuntime(
        provider=config.provider,
        model=config.model,
        base_url=config.base_url,
        api_key=api_key,
    )
