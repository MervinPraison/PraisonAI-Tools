"""Set-up and shutdown of the Langfuse and LangSmith providers, with a fake OpenTelemetry."""

import sys
from unittest.mock import MagicMock

import pytest

import praisonai_tools
from praisonai_tools.observability.providers.langfuse_provider import LangfuseProvider
from praisonai_tools.observability.providers.langsmith_provider import LangSmithProvider

EXPORTER = "opentelemetry.exporter.otlp.proto.http.trace_exporter"
MODULES = [
    "opentelemetry", "opentelemetry.sdk", "opentelemetry.sdk.trace", "opentelemetry.sdk.trace.export",
    "opentelemetry.sdk.resources", "opentelemetry.exporter", "opentelemetry.exporter.otlp",
    "opentelemetry.exporter.otlp.proto", "opentelemetry.exporter.otlp.proto.http", EXPORTER,
]

CASES = [
    (LangfuseProvider, "Langfuse", {"public_key": "pk", "secret_key": "sk"},
     "https://cloud.langfuse.com/api/public/otel/v1/traces", {"Authorization": "Basic cGs6c2s="}),
    (LangfuseProvider, "Langfuse", {"public_key": "pk", "secret_key": "sk", "host": "http://box"},
     "http://box/api/public/otel/v1/traces", {"Authorization": "Basic cGs6c2s="}),
    (LangSmithProvider, "LangSmith", {"api_key": "k"},
     "https://api.smith.langchain.com/otel/v1/traces",
     {"x-api-key": "k", "Langsmith-Project": "default"}),
    (LangSmithProvider, "LangSmith", {"api_key": "k", "project": "p", "endpoint": "http://box"},
     "http://box/otel/v1/traces", {"x-api-key": "k", "Langsmith-Project": "p"}),
]


@pytest.fixture
def otel(monkeypatch):
    for var in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_HOST",
                "LANGSMITH_API_KEY", "LANGSMITH_PROJECT", "LANGSMITH_ENDPOINT"):
        monkeypatch.delenv(var, raising=False)
    root = MagicMock()
    for name in MODULES:
        module = root
        for part in name.split(".")[1:]:
            module = getattr(module, part)
        monkeypatch.setitem(sys.modules, name, module)
    return root


@pytest.mark.parametrize("provider_class,label,kwargs,endpoint,headers", CASES)
def test_init_and_shutdown(otel, provider_class, label, kwargs, endpoint, headers):
    provider = provider_class()
    assert provider.is_available()
    assert provider.init(**kwargs) is True
    assert provider._initialized

    exporter = sys.modules[EXPORTER].OTLPSpanExporter
    exporter.assert_called_once_with(endpoint=endpoint, headers=headers)
    otel.sdk.trace.export.SimpleSpanProcessor.assert_called_once_with(exporter.return_value)
    version = praisonai_tools.__version__
    otel.sdk.resources.Resource.create.assert_called_once_with({
        "service.name": "praisonai",
        "service.version": version,
        "praisonai.version": version,
        "praisonai.framework": "praisonai",
    })
    tracer_provider = otel.sdk.trace.TracerProvider.return_value
    otel.sdk.trace.TracerProvider.assert_called_once_with(
        resource=otel.sdk.resources.Resource.create.return_value)
    tracer_provider.add_span_processor.assert_called_once_with(
        otel.sdk.trace.export.SimpleSpanProcessor.return_value)
    otel.trace.set_tracer_provider.assert_called_once_with(tracer_provider)
    otel.trace.get_tracer.assert_called_once_with("praisonai.observability")
    assert provider._tracer is otel.trace.get_tracer.return_value

    tracer_provider.shutdown.side_effect = RuntimeError
    provider.shutdown()
    tracer_provider.shutdown.assert_called_once_with()
    assert not provider._initialized


@pytest.mark.parametrize("provider_class,label,kwargs,endpoint,headers", CASES[::2])
def test_init_refused(monkeypatch, capsys, otel, provider_class, label, kwargs, endpoint, headers):
    provider = provider_class()
    assert provider.init() is False
    otel.sdk.trace.TracerProvider.assert_not_called()

    otel.sdk.trace.TracerProvider.side_effect = RuntimeError("boom")
    assert provider.init(**kwargs) is False
    assert capsys.readouterr().out == f"{label} init failed: boom\n"
    provider.shutdown()
    assert not provider._initialized

    monkeypatch.setitem(sys.modules, EXPORTER, None)
    assert provider.is_available() is False
    assert provider.init(**kwargs) is False
    assert capsys.readouterr().out == ""
