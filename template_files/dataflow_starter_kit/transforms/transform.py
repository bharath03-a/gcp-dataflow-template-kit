"""Transform operations with Beam and OpenTelemetry instrumentation."""

import logging
import time

import apache_beam as beam
from apache_beam.metrics.metric import Metrics
from opentelemetry import metrics, trace

from dataflow_starter_kit.utils.observability import configure_observability


class ProcessElement(beam.DoFn):
    """Parse lap-time records while emitting operational telemetry."""

    def __init__(self) -> None:
        self.processed = Metrics.counter(self.__class__, "processed_elements")
        self.failed = Metrics.counter(self.__class__, "failed_elements")
        self.duration_ms = Metrics.distribution(self.__class__, "element_duration_ms")
        self._tracer = None
        self._otel_processed = None
        self._otel_failed = None
        self._otel_duration = None

    def setup(self) -> None:
        """Initialize an OTLP exporter once in each Beam worker process."""
        configure_observability()
        self._tracer = trace.get_tracer(__name__)
        meter = metrics.get_meter(__name__)
        self._otel_processed = meter.create_counter(
            "beam.elements.processed", unit="{element}", description="Parsed elements"
        )
        self._otel_failed = meter.create_counter(
            "beam.elements.failed", unit="{element}", description="Rejected elements"
        )
        self._otel_duration = meter.create_histogram(
            "beam.element.duration", unit="ms", description="Element processing latency"
        )

    def process(self, element: str):
        """Parse a ``Name - time`` record and record success, errors, and latency."""
        started = time.perf_counter()
        tracer = self._tracer or trace.get_tracer(__name__)

        with tracer.start_as_current_span("beam.process_element") as span:
            span.set_attribute("beam.transform", self.__class__.__name__)
            try:
                time_str = element.split("-", maxsplit=1)[1].strip()
                processed = float(time_str)
                self.processed.inc()
                if self._otel_processed:
                    self._otel_processed.add(1)
                span.set_attribute("processing.outcome", "success")
                logging.info("Element - %s -> %s", element, processed)
                yield processed
            except (IndexError, ValueError) as exc:
                self.failed.inc()
                if self._otel_failed:
                    self._otel_failed.add(1)
                span.set_attribute("processing.outcome", "error")
                span.record_exception(exc)
                logging.warning("Rejected element %r: %s", element, exc)
            finally:
                elapsed_ms = (time.perf_counter() - started) * 1000
                self.duration_ms.update(round(elapsed_ms))
                if self._otel_duration:
                    self._otel_duration.record(elapsed_ms)
