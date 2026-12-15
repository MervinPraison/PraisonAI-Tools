"""Tests for the Agnost AI observability provider."""

import sys
from unittest.mock import patch

import pytest

from praisonai_tools.observability.base import SpanKind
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


class TestAgnostProviderConfig:
    """Configuration and registration (no OpenTelemetry needed)."""

    def test_init_without_project_id_returns_false(self):
        with patch.dict("os.environ", {}, clear=True):
            assert AgnostProvider().init() is False

    def test_check_connection_before_init(self):
        ok, message = AgnostProvider().check_connection()
        assert ok is False
        assert "not initialized" in message

    def test_loaded_by_manager(self):
        ObservabilityManager._providers.pop("agnost", None)
        sys.modules.pop("praisonai_tools.observability.providers.agnost_provider", None)
        ObservabilityManager()._load_provider("agnost")
        assert ObservabilityManager._providers["agnost"].name == "agnost"

    def test_detected_from_env(self):
        ObservabilityManager()._load_provider("agnost")
        with patch.dict("os.environ", {"AGNOST_PROJECT_ID": "proj-123"}, clear=True):
            assert detect_provider() == "agnost"
            assert "agnost" in ObservabilityManager.get_available_providers()


class TestAgnostProviderExport:
    """Span export over OpenTelemetry."""

    def setup_method(self):
        pytest.importorskip("opentelemetry.sdk.trace")
        pytest.importorskip("opentelemetry.exporter.otlp.proto.http.trace_exporter")

    def test_exporter_targets_agnost_collector(self):
        provider = AgnostProvider()
        with patch.dict("os.environ", {"AGNOST_PROJECT_ID": "proj-123"}):
            _, calls = _init_with_memory_exporter(provider)
        assert calls["endpoint"] == "https://otel.agnost.ai/v1/traces"
        assert calls["headers"] == {"X-Agnost-Project-ID": "proj-123"}
        assert provider.check_connection()[0] is True
        provider.shutdown()

    def test_project_id_and_endpoint_kwargs(self):
        provider = AgnostProvider()
        with patch.dict("os.environ", {}, clear=True):
            _, calls = _init_with_memory_exporter(
                provider, project_id="proj-kw", endpoint="http://localhost:4318/v1/traces"
            )
        assert calls["endpoint"] == "http://localhost:4318/v1/traces"
        assert calls["headers"] == {"X-Agnost-Project-ID": "proj-kw"}
        provider.shutdown()

    def test_agent_llm_and_tool_spans(self):
        provider = AgnostProvider()
        exporter, _ = _init_with_memory_exporter(provider, project_id="proj-123", user_id="u-42")

        with provider.trace("support", session_id="sess-123"):
            with provider.span("support", kind=SpanKind.AGENT) as agent:
                agent.attributes["input.value"] = "What is the weather in Paris?"
                provider.log_llm_call("gpt-4o-mini", "hi", "hello", input_tokens=12, output_tokens=3)
                provider.log_tool_call("get_weather", {"city": "Paris"}, "sunny")
                agent.attributes["output.value"] = "It is sunny."

        spans = _finished(provider, exporter)
        agent_span = spans["support"]
        llm_span = spans["llm.gpt-4o-mini"]
        tool_span = spans["tool.get_weather"]

        assert agent_span.attributes["gen_ai.operation.name"] == "invoke_agent"
        assert agent_span.attributes["gen_ai.agent.name"] == "support"
        assert agent_span.attributes["output.value"] == "It is sunny."
        assert agent_span.parent is None

        assert llm_span.attributes["gen_ai.request.model"] == "gpt-4o-mini"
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

    def test_session_defaults_to_trace_id(self):
        provider = AgnostProvider()
        exporter, _ = _init_with_memory_exporter(provider, project_id="proj-123")
        with provider.trace("run") as trace_obj:
            provider.log_tool_call("search", {"q": "x"}, "y")
        spans = _finished(provider, exporter)
        assert spans["tool.search"].attributes["agnost.session_id"] == trace_obj.trace_id
        provider.shutdown()

    def test_user_id_from_config(self):
        provider = AgnostProvider(ObservabilityConfig(user_id="u-cfg"))
        exporter, _ = _init_with_memory_exporter(provider, project_id="proj-123")
        provider.log_tool_call("search", {"q": "x"}, "y")
        assert _finished(provider, exporter)["tool.search"].attributes["agnost.user_id"] == "u-cfg"
        provider.shutdown()

    def test_error_status(self):
        from opentelemetry.trace import StatusCode

        provider = AgnostProvider()
        exporter, _ = _init_with_memory_exporter(provider, project_id="proj-123")
        provider.log_tool_call("search", {"q": "x"}, None, error=ValueError("boom"))
        span = _finished(provider, exporter)["tool.search"]
        assert span.status.status_code == StatusCode.ERROR
        assert "gen_ai.tool.call.result" not in span.attributes
        provider.shutdown()

    def test_obs_init_loads_agnost(self):
        ObservabilityManager._instance = None
        ObservabilityManager._providers.pop("agnost", None)
        sys.modules.pop("praisonai_tools.observability.providers.agnost_provider", None)
        mgr = ObservabilityManager()
        with patch.dict("os.environ", {"AGNOST_PROJECT_ID": "proj-123"}):
            assert mgr.init(provider="agnost", auto_instrument=False) is True
        assert mgr.provider.name == "agnost"
        assert mgr.doctor()["connection_status"] is True
        mgr.shutdown()
        ObservabilityManager._instance = None
