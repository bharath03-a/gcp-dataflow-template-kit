"""Optional OpenTelemetry setup for generated Beam pipelines.

The exporter is disabled unless OTEL_EXPORTER_OTLP_ENDPOINT is set. This keeps
local DirectRunner jobs dependency-light while allowing Dataflow workers to
send traces and metrics to any OTLP-compatible collector.
"""

from __future__ import annotations

import atexit
import os
import threading
from dataclasses import dataclass

from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor


@dataclass(frozen=True)
class ObservabilityConfig:
    """Environment-driven OTLP exporter configuration."""

    endpoint: str | None
    service_name: str
    environment: str
    export_interval_ms: int
    insecure: bool

    @classmethod
    def from_env(cls) -> ObservabilityConfig:
        """Load OpenTelemetry settings without requiring an endpoint locally."""
        endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT") or None
        return cls(
            endpoint=endpoint,
            service_name=os.getenv("OTEL_SERVICE_NAME", "dataflow-starter-kit"),
            environment=os.getenv("DEPLOYMENT_ENVIRONMENT", "local"),
            export_interval_ms=int(os.getenv("OTEL_METRIC_EXPORT_INTERVAL", "30000")),
            insecure=os.getenv("OTEL_EXPORTER_OTLP_INSECURE", "true").lower()
            in {"1", "true", "yes"},
        )


_lock = threading.Lock()
_initialized = False
_providers: tuple[TracerProvider, MeterProvider] | None = None


def configure_observability(
    config: ObservabilityConfig | None = None,
) -> tuple[TracerProvider, MeterProvider] | None:
    """Configure OTLP traces and metrics once in the current worker process.

    Returns the providers when export is enabled and ``None`` when no endpoint
    is configured. Beam workers can safely call this from ``DoFn.setup``.
    """
    global _initialized, _providers

    config = config or ObservabilityConfig.from_env()
    if not config.endpoint:
        return None

    with _lock:
        if _initialized:
            return _providers

        resource = Resource.create(
            {
                "service.name": config.service_name,
                "deployment.environment.name": config.environment,
                "service.namespace": "apache-beam",
            }
        )

        tracer_provider = TracerProvider(resource=resource)
        tracer_provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=config.endpoint, insecure=config.insecure))
        )
        trace.set_tracer_provider(tracer_provider)

        metric_reader = PeriodicExportingMetricReader(
            OTLPMetricExporter(endpoint=config.endpoint, insecure=config.insecure),
            export_interval_millis=config.export_interval_ms,
        )
        meter_provider = MeterProvider(resource=resource, metric_readers=[metric_reader])
        metrics.set_meter_provider(meter_provider)

        _providers = (tracer_provider, meter_provider)
        _initialized = True
        atexit.register(shutdown_observability)
        return _providers


def shutdown_observability() -> None:
    """Flush pending telemetry before a worker exits."""
    global _providers
    if _providers is None:
        return
    tracer_provider, meter_provider = _providers
    tracer_provider.shutdown()
    meter_provider.shutdown()
    _providers = None
