"""
Agnost AI Provider

Sends PraisonAI traces to Agnost AI over OpenTelemetry (OTLP/HTTP).
https://agnost.ai/
"""

import json
import logging
import os
import threading
from typing import Any, Optional

from praisonai_tools.observability.base import BaseObservabilityProvider, Span, SpanKind, SpanStatus, Trace
from praisonai_tools.observability.config import ObservabilityConfig
from praisonai_tools.observability.manager import ObservabilityManager


logger = logging.getLogger(__name__)
_REDACTED = "[REDACTED]"
_INPUT_ATTRIBUTES = {"input", "tool.arguments", "gen_ai.tool.call.arguments", "gen_ai.input.messages"}
_OUTPUT_ATTRIBUTES = {"output", "tool.result", "gen_ai.tool.call.result", "gen_ai.output.messages"}


def _otel_id(value: str, bits: int) -> int:
    """Map a PraisonAI uuid string to a non-zero OTel trace (128-bit) or span (64-bit) id."""
    return int(value.replace("-", "")[: bits // 4], 16) or 1


class AgnostProvider(BaseObservabilityProvider):
    """Agnost AI observability provider using OpenTelemetry."""

    name = "agnost"

    def __init__(self, config: Optional[ObservabilityConfig] = None):
        """Initialize Agnost AI provider."""
        super().__init__(config)
        self._tracer_provider = None
        self._tracer = None
        self._next_ids = threading.local()
        self._user_id = None

    def is_available(self) -> bool:
        """Check if required SDKs are available."""
        try:
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            return True
        except ImportError:
            return False

    def init(self, **kwargs) -> bool:
        """Initialize the OTLP exporter for Agnost AI."""
        project_id = kwargs.get("project_id") or os.getenv("AGNOST_PROJECT_ID")
        if not project_id or not self.is_available():
            return False
        try:
            from opentelemetry.sdk.trace import TracerProvider
            from opentelemetry.sdk.trace.export import BatchSpanProcessor
            from opentelemetry.sdk.trace.id_generator import RandomIdGenerator
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.sdk.resources import Resource

            self._user_id = kwargs.get("user_id") or self.config.user_id
            ids = self._next_ids

            class _PraisonIdGenerator(RandomIdGenerator):
                # The SDK requests IDs synchronously on the thread that starts the span.
                def generate_trace_id(self):
                    return getattr(ids, "trace_id", None) or super().generate_trace_id()

                def generate_span_id(self):
                    return getattr(ids, "span_id", None) or super().generate_span_id()

            endpoint = kwargs.get("endpoint") or os.getenv("AGNOST_OTEL_ENDPOINT", "https://otel.agnost.ai/v1/traces")
            resource = Resource.create({"service.name": self.config.project_name or "praisonai", "praisonai.version": ObservabilityManager._get_version()})
            self._tracer_provider = TracerProvider(resource=resource, id_generator=_PraisonIdGenerator())
            self._tracer_provider.add_span_processor(
                BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, headers={"X-Agnost-Project-ID": project_id}))
            )
            self._tracer = self._tracer_provider.get_tracer("praisonai.observability")
            self._initialized = True
            return True
        except Exception as error:
            logger.warning("Agnost initialization failed (%s)", type(error).__name__)
            return False

    def shutdown(self) -> None:
        """Flush pending spans and shut down."""
        if self._tracer_provider:
            try:
                self._tracer_provider.shutdown()
            except Exception:
                pass
        self._initialized = False

    def check_connection(self) -> tuple:
        """Check Agnost AI configuration."""
        if not self._initialized:
            return False, "Agnost AI not initialized"
        return True, "Agnost AI project ID configured"

    def start_span(
        self,
        name: str,
        kind: SpanKind = SpanKind.CUSTOM,
        parent: Optional[Span] = None,
        attributes: Optional[dict[str, Any]] = None,
    ) -> Span:
        """Capture the originating conversation before the span can outlive it."""
        parent_span = parent or (self._span_stack[-1] if self._span_stack else None)
        span = super().start_span(name, kind, parent, dict(attributes or {}))
        trace = self._current_trace
        if trace and trace.trace_id == span.context.trace_id:
            session_id, user_id = trace.session_id, trace.user_id
        elif parent_span:
            session_id = parent_span.attributes.get("agnost.session_id")
            user_id = parent_span.attributes.get("agnost.user_id")
        else:
            session_id, user_id = None, None
        span.attributes["agnost.session_id"] = (
            session_id or self.config.session_id or span.context.trace_id
        )
        user_id = user_id or self._user_id
        if user_id:
            span.attributes["agnost.user_id"] = user_id
        return span

    def _export_attributes(self, span: Span) -> dict[str, Any]:
        """Apply the content flags at the export boundary, including automatic spans."""
        attrs = {}
        for key, value in span.attributes.items():
            if self.config.redact_inputs and (
                key in _INPUT_ATTRIBUTES or key.startswith(("input.", "gen_ai.prompt."))
            ):
                attrs[key] = _REDACTED
            elif self.config.redact_outputs and (
                key in _OUTPUT_ATTRIBUTES or key.startswith(("output.", "gen_ai.completion."))
            ):
                attrs[key] = _REDACTED
            else:
                attrs[key] = value if isinstance(value, (str, bool, int, float)) else str(value)
        return attrs

    def export_span(self, span: Span) -> bool:
        """Export a span to Agnost AI with GenAI semantic convention attributes."""
        if not self._initialized or not self._tracer:
            return False
        try:
            from opentelemetry import context, trace
            from opentelemetry.trace import NonRecordingSpan, SpanContext, Status, StatusCode, TraceFlags

            trace_id = _otel_id(span.context.trace_id, 128)
            parent = span.context.parent_span_id
            ctx = context.Context()
            if parent and parent != "root":
                parent_ctx = SpanContext(trace_id, _otel_id(parent, 64), is_remote=False, trace_flags=TraceFlags(1))
                ctx = trace.set_span_in_context(NonRecordingSpan(parent_ctx))

            attrs = self._export_attributes(span)
            # Export can also receive a span created outside this provider.
            attrs.setdefault("agnost.session_id", self.config.session_id or span.context.trace_id)
            if self._user_id:
                attrs.setdefault("agnost.user_id", self._user_id)
            name = span.name
            if span.kind in (SpanKind.AGENT, SpanKind.WORKFLOW):
                attrs["gen_ai.operation.name"] = "invoke_agent" if span.kind == SpanKind.AGENT else "invoke_workflow"
                attrs["gen_ai.agent.name"] = span.name
            elif span.kind == SpanKind.TOOL:
                tool = span.tool_name or span.name
                name = tool if tool.startswith("tool.") else f"tool.{tool}"
                attrs.update({"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": tool.removeprefix("tool.")})
                if span.tool_input is not None:
                    attrs["gen_ai.tool.call.arguments"] = (
                        _REDACTED if self.config.redact_inputs else json.dumps(span.tool_input, default=str)
                    )
                if span.tool_output is not None:
                    attrs["gen_ai.tool.call.result"] = (
                        _REDACTED if self.config.redact_outputs else str(span.tool_output)
                    )
            elif span.kind == SpanKind.LLM and span.model and "/" in span.model:
                attrs.setdefault("gen_ai.system", span.model.split("/", 1)[0])
            if span.model:
                attrs["gen_ai.request.model"] = span.model
            if span.input_tokens is not None:
                attrs["gen_ai.usage.input_tokens"] = span.input_tokens
            if span.output_tokens is not None:
                attrs["gen_ai.usage.output_tokens"] = span.output_tokens

            self._next_ids.trace_id, self._next_ids.span_id = trace_id, _otel_id(span.context.span_id, 64)
            try:
                start_ns = int(span.start_time.timestamp() * 1e9)
                otel_span = self._tracer.start_span(name, context=ctx, attributes=attrs, start_time=start_ns)
            finally:
                self._next_ids.trace_id = self._next_ids.span_id = None
            if span.status == SpanStatus.ERROR or span.error_message is not None:
                description = None if self.config.redact_outputs else span.error_message
                otel_span.set_status(Status(StatusCode.ERROR, description))
            end_ns = int(span.end_time.timestamp() * 1e9) if span.end_time else None
            otel_span.end(end_time=end_ns)
            return True
        except Exception as error:
            # Exception messages may include the captured content or its destination.
            logger.debug("Agnost span export failed (%s)", type(error).__name__)
            return False

    def export_trace(self, trace_obj: Trace) -> bool:
        """Spans are exported individually via OTel."""
        return self._initialized


# Auto-register provider
ObservabilityManager.register_provider("agnost", AgnostProvider)
