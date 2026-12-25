"""Shared OpenTelemetry set-up of the providers that receive spans over OTLP/HTTP."""

from typing import Dict, Optional

from praisonai_tools.observability.base import BaseObservabilityProvider
from praisonai_tools.observability.config import ObservabilityConfig
from praisonai_tools.observability.manager import ObservabilityManager


class OTLPProvider(BaseObservabilityProvider):
    """Base with the availability check, tracer provider and shutdown."""
    
    def __init__(self, config: Optional[ObservabilityConfig] = None):
        """Initialize the provider."""
        super().__init__(config)
        self._tracer_provider = None
        self._tracer = None
    
    def is_available(self) -> bool:
        """Check if required SDKs are available."""
        try:
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            return True
        except ImportError:
            return False
    
    def _set_tracer_provider(self, endpoint: str, headers: Dict[str, str]) -> None:
        """Make a tracer provider with PraisonAI branding that exports to ``endpoint`` the global one."""
        from opentelemetry import trace
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        
        version = ObservabilityManager._get_version()
        resource = Resource.create({
            "service.name": "praisonai",
            "service.version": version,
            "praisonai.version": version,
            "praisonai.framework": "praisonai",
        })
        self._tracer_provider = TracerProvider(resource=resource)
        self._tracer_provider.add_span_processor(
            SimpleSpanProcessor(OTLPSpanExporter(endpoint=endpoint, headers=headers))
        )
        trace.set_tracer_provider(self._tracer_provider)
    
    def shutdown(self) -> None:
        """Shutdown the provider."""
        if self._tracer_provider:
            try:
                self._tracer_provider.shutdown()
            except Exception:
                pass
        self._initialized = False
