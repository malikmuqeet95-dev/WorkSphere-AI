"""Small bounded read-only tool dispatcher; LangGraph and writes are next batch."""

import json
from threading import Lock
from time import monotonic

from pydantic import ValidationError

from app.agents import knowledge, report
from app.agents.contracts import ACTIVE_TIMEOUT_SECONDS, AgentError, AgentState
from app.agents.registry import get_tool
from app.llm.errors import LLMError


class ReadOnlyTools:
    """Trusted internal caller only; no session/token/identity args exposed to model."""

    def __init__(self, factory, scope, settings):
        self._factory, self._scope, self._settings = factory, scope, settings
        self._state = AgentState().transition("RUNNING")
        self._deadline = monotonic() + ACTIVE_TIMEOUT_SECONDS
        self._lock = Lock()

    @property
    def state(self):
        return self._state

    def _remaining(self):
        remaining = self._deadline - monotonic()
        if remaining <= 0:
            raise AgentError("AGENT_TIMEOUT")
        return remaining

    def _provider_settings(self):
        left = int(self._remaining())
        if left < 5:
            raise AgentError("AGENT_TIMEOUT")
        if self._settings.llm_provider == "disabled":
            raise LLMError("LLM_DISABLED")
        if self._settings.llm_provider == "groq" and not (
            self._scope.allow_cloud and self._settings.llm_allow_cloud
        ):
            raise AgentError("AGENT_CLOUD_CONSENT_REQUIRED")
        return self._settings.model_copy(
            update={
                "llm_timeout_seconds": min(left, self._settings.llm_timeout_seconds)
            }
        )

    def invoke(self, name: str, arguments: dict):
        with self._lock:
            self._remaining()
            self._state = self._state.step(tool=True)
            spec = get_tool(name)
            try:
                # JSON mode allows UUID strings at the tool boundary but preserves
                # strict numeric and boolean property validation.
                if not isinstance(arguments, dict):
                    raise ValueError
                encoded = json.dumps(arguments, allow_nan=False)
                if len(encoded) > 12000:
                    raise ValueError
                args = spec.input_model.model_validate_json(encoded)
            except (ValidationError, ValueError, TypeError, RecursionError):
                raise AgentError("AGENT_INVALID_ARGUMENTS") from None
            if name == "search_knowledge":
                result = knowledge.search_knowledge(self._factory, self._scope, args)
            elif name == "summarize_document":
                result = knowledge.summarize_document(
                    self._factory, self._scope, args, self._provider_settings
                )
            elif name == "generate_report":
                result = report.generate_report(
                    self._factory, self._scope, args, self._provider_settings
                )
            else:
                raise AgentError("AGENT_TOOL_NOT_ALLOWED")
            self._remaining()
            return result

    def complete(self):
        with self._lock:
            self._remaining()
            self._state = self._state.transition("COMPLETED")
            return self._state
