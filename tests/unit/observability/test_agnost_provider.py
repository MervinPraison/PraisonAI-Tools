"""Tests for the Agnost AI observability provider."""

import sys
from unittest.mock import patch

import pytest

from praisonai_tools.observability.base import SpanKind, SpanStatus
from praisonai_tools.observability.config import ObservabilityConfig, detect_provider
from praisonai_tools.observability.manager import ObservabilityManager
from praisonai_tools.observability.providers.agnost_provider import AgnostProvider


def _init_with_memory_exporter(provider, **kwargs):
    """Initialize the provider with an in-memory exporter instead of OTLP/HTTP."""
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    exporter = InMemorySpanExporter()
    calls = {}

    def fake_otlp(**exporter_kwargs):
        calls.update(exporter_kwargs)
        return exporter

    with patch(
        "opentelemetry.exporter.otlp.proto.http.trace_exporter.OTLPSpanExporter",
        side_effect=fake_otlp,
    ):
        assert provider.init(**kwargs) is True
    return exporter, calls


def _finished(provider, exporter):
    provider._tracer_provider.force_flush()
    return {s.name: s for s in exporter.get_finished_spans()}


@pytest.fixture
def isolated_manager(monkeypatch):
    from praisonai_tools.observability import providers as provider_package

    module = "praisonai_tools.observability.providers.agnost_provider"
    providers = dict(ObservabilityManager._providers)
    providers.pop("agnost", None)
    monkeypatch.setattr(ObservabilityManager, "_instance", None)
    monkeypatch.setattr(ObservabilityManager, "_providers", providers)
    monkeypatch.delattr(provider_package, "agnost_provider", raising=False)
    monkeypatch.delitem(sys.modules, module, raising=False)
    try:
        yield ObservabilityManager()
    finally:
        provider_package.__dict__.pop("agnost_provider", None)
        sys.modules.pop(module, None)


class TestAgnostProviderConfig:
    """Configuration and registration (no OpenTelemetry needed)."""

    def test_init_without_project_id_returns_false(self):
        with patch.dict("os.environ", {}, clear=True):
            assert AgnostProvider().init() is False

    def test_check_connection_before_init(self):
        ok, message = AgnostProvider().check_connection()
        assert ok is False
        assert "not initialized" in message

    def test_loaded_by_manager(self, isolated_manager):
        isolated_manager._load_provider("agnost")
        assert ObservabilityManager._providers["agnost"].name == "agnost"

    def test_detected_from_env(self, isolated_manager):
        isolated_manager._load_provider("agnost")
        with patch.dict("os.environ", {"AGNOST_PROJECT_ID": "proj-123"}, clear=True):
            assert detect_provider() == "agnost"
            assert "agnost" in isolated_manager.get_available_providers()

    def test_public_provider_import_paths(self):
        from praisonai_tools.observability import AgnostProvider as RootProvider
        from praisonai_tools.observability.providers import AgnostProvider as PackageProvider

        assert RootProvider is PackageProvider


class TestAgnostProviderExport:
    """Span export over OpenTelemetry."""

    def setup_method(self):
        pytest.importorskip("opentelemetry.sdk.trace")
        pytest.importorskip("opentelemetry.exporter.otlp.proto.http.trace_exporter")

    def test_exporter_targets_agnost_collector(self):
        provider = AgnostProvider()
        with patch.dict("os.environ", {"AGNOST_PROJECT_ID": "proj-123"}, clear=True):
            _, calls = _init_with_memory_exporter(provider)
        assert calls["endpoint"] == "https://otel.agnost.ai/v1/traces"
        assert calls["headers"] == {"X-Agnost-Project-ID": "proj-123"}
        assert provider.check_connection()[0] is True
        provider.shutdown()

    def test_project_id_and_endpoint_kwargs(self):
        provider = AgnostProvider()
        with patch.dict("os.environ", {"AGNOST_OTEL_ENDPOINT": "http://localhost:5000/v1/traces"}, clear=True):
            _, calls = _init_with_memory_exporter(
                provider, project_id="proj-kw", endpoint="http://localhost:4318/v1/traces"
            )
        assert calls["endpoint"] == "http://localhost:4318/v1/traces"
        assert calls["headers"] == {"X-Agnost-Project-ID": "proj-kw"}
        provider.shutdown()

    def test_endpoint_from_env(self):
        provider = AgnostProvider()
        endpoint = "http://localhost:4318/v1/traces"
        with patch.dict("os.environ", {"AGNOST_OTEL_ENDPOINT": endpoint}, clear=True):
            _, calls = _init_with_memory_exporter(provider, project_id="proj-123")
        assert calls["endpoint"] == endpoint
        provider.shutdown()

    def test_init_diagnostics_exclude_exporter_error_content(self, caplog):
        provider = AgnostProvider()
        with patch(
            "opentelemetry.exporter.otlp.proto.http.trace_exporter.OTLPSpanExporter",
            side_effect=ValueError("private exporter configuration"),
        ):
            assert provider.init(project_id="proj-123") is False
        assert "Agnost initialization failed (ValueError)" in caplog.text
        assert "private exporter configuration" not in caplog.text
        provider.shutdown()

    def test_agent_llm_and_tool_spans(self):
        provider = AgnostProvider()
        exporter, _ = _init_with_memory_exporter(provider, project_id="proj-123", user_id="u-42")

        with provider.trace("support", session_id="sess-123"):
            with provider.span("support", kind=SpanKind.AGENT) as agent:
                agent.attributes["input.value"] = "What is the weather in Paris?"
                provider.log_llm_call("openai/gpt-4o-mini", "hi", "hello", input_tokens=12, output_tokens=3)
                provider.log_tool_call("get_weather", {"city": "Paris"}, "sunny")
                agent.attributes["output.value"] = "It is sunny."

        spans = _finished(provider, exporter)
        agent_span = spans["support"]
        llm_span = spans["llm.openai/gpt-4o-mini"]
        tool_span = spans["tool.get_weather"]

        assert agent_span.attributes["gen_ai.operation.name"] == "invoke_agent"
        assert agent_span.attributes["gen_ai.agent.name"] == "support"
        assert agent_span.attributes["output.value"] == "It is sunny."
        assert agent_span.parent is None

        assert llm_span.attributes["gen_ai.request.model"] == "openai/gpt-4o-mini"
        assert llm_span.attributes["gen_ai.system"] == "openai"
        assert llm_span.attributes["gen_ai.usage.input_tokens"] == 12
        assert llm_span.attributes["gen_ai.usage.output_tokens"] == 3
        assert llm_span.attributes["input"] == "hi"

        assert tool_span.attributes["gen_ai.operation.name"] == "execute_tool"
        assert tool_span.attributes["gen_ai.tool.name"] == "get_weather"
        assert tool_span.attributes["gen_ai.tool.call.arguments"] == '{"city": "Paris"}'
        assert tool_span.attributes["gen_ai.tool.call.result"] == "sunny"

        # One trace, children linked to the agent span, one conversation and user.
        for child in (llm_span, tool_span):
            assert child.context.trace_id == agent_span.context.trace_id
            assert child.parent.span_id == agent_span.context.span_id
        for s in spans.values():
            assert s.attributes["agnost.session_id"] == "sess-123"
            assert s.attributes["agnost.user_id"] == "u-42"
            assert s.end_time >= s.start_time
        provider.shutdown()

    def test_unqualified_model_does_not_assume_provider(self):
        provider = AgnostProvider()
        exporter, _ = _init_with_memory_exporter(provider, project_id="proj-123")
        provider.log_llm_call("claude-sonnet", "hi", "hello")
        assert "gen_ai.system" not in _finished(provider, exporter)["llm.claude-sonnet"].attributes
        provider.shutdown()

    def test_session_defaults_to_trace_id(self):
        provider = AgnostProvider()
        exporter, _ = _init_with_memory_exporter(provider, project_id="proj-123")
        with provider.trace("run") as trace_obj:
            provider.log_tool_call("search", {"q": "x"}, "y")
        spans = _finished(provider, exporter)
        assert spans["tool.search"].attributes["agnost.session_id"] == trace_obj.trace_id
        provider.shutdown()

    def test_late_span_keeps_originating_conversation(self):
        provider = AgnostProvider()
        exporter, _ = _init_with_memory_exporter(provider, project_id="proj-123")
        try:
            trace = provider.start_trace("first", session_id="session-a", user_id="user-a")
            span = provider.start_span("late")
            provider.end_trace(trace)
            provider.start_trace("second", session_id="session-b", user_id="user-b")
            provider.end_span(span)
            provider.end_trace()

            exported = _finished(provider, exporter)["late"]
            assert exported.attributes["agnost.session_id"] == "session-a"
            assert exported.attributes["agnost.user_id"] == "user-a"
        finally:
            provider.shutdown()

    @pytest.mark.parametrize("redact_inputs,redact_outputs", [(True, False), (False, True), (True, True)])
    def test_redacts_automatically_captured_content(self, redact_inputs, redact_outputs):
        from opentelemetry.trace import StatusCode

        provider = AgnostProvider(ObservabilityConfig(redact_inputs=redact_inputs, redact_outputs=redact_outputs))
        exporter, _ = _init_with_memory_exporter(provider, project_id="proj-123")
        try:
            input_attributes = ("input", "input.value", "gen_ai.prompt.0.content", "tool.arguments")
            output_attributes = ("output", "output.value", "gen_ai.completion.0.content")
            span = provider.start_span("search", SpanKind.TOOL)
            span.attributes.update(dict.fromkeys(input_attributes, "private input"))
            span.attributes.update(dict.fromkeys(output_attributes, "private output"))
            span.tool_input = {"q": "private input"}
            span.tool_output = "private output"
            span.error_message = "private error"
            provider.end_span(span, SpanStatus.ERROR)

            exported = _finished(provider, exporter)["tool.search"]
            expected_input = "[REDACTED]" if redact_inputs else "private input"
            expected_output = "[REDACTED]" if redact_outputs else "private output"
            for key in input_attributes:
                assert exported.attributes[key] == expected_input
            for key in (*output_attributes, "gen_ai.tool.call.result"):
                assert exported.attributes[key] == expected_output
            expected_arguments = "[REDACTED]" if redact_inputs else '{"q": "private input"}'
            assert exported.attributes["gen_ai.tool.call.arguments"] == expected_arguments
            assert exported.attributes["gen_ai.tool.name"] == "search"
            assert exported.status.status_code == StatusCode.ERROR
            assert exported.status.description == (None if redact_outputs else "private error")
        finally:
            provider.shutdown()

    def test_user_id_from_config(self):
        provider = AgnostProvider(ObservabilityConfig(user_id="u-cfg"))
        exporter, _ = _init_with_memory_exporter(provider, project_id="proj-123")
        provider.log_tool_call("search", {"q": "x"}, "y")
        assert _finished(provider, exporter)["tool.search"].attributes["agnost.user_id"] == "u-cfg"
        provider.shutdown()

    @pytest.mark.parametrize("message", ["boom", ""])
    def test_error_status(self, message):
        from opentelemetry.trace import StatusCode

        provider = AgnostProvider()
        exporter, _ = _init_with_memory_exporter(provider, project_id="proj-123")
        provider.log_tool_call("search", {"q": "x"}, None, error=ValueError(message))
        span = _finished(provider, exporter)["tool.search"]
        assert span.status.status_code == StatusCode.ERROR
        assert "gen_ai.tool.call.result" not in span.attributes
        provider.shutdown()

    def test_obs_init_loads_agnost(self, isolated_manager, monkeypatch):
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

        monkeypatch.setenv("AGNOST_PROJECT_ID", "proj-123")
        with patch(
            "opentelemetry.exporter.otlp.proto.http.trace_exporter.OTLPSpanExporter",
            return_value=InMemorySpanExporter(),
        ):
            assert isolated_manager.init(provider="agnost", auto_instrument=False) is True
        try:
            assert isolated_manager.provider.name == "agnost"
            assert isolated_manager.doctor()["connection_status"] is True
        finally:
            isolated_manager.shutdown()
