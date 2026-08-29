"""Tests for the generated template's telemetry instrumentation."""

import sys
from pathlib import Path

import apache_beam as beam
from apache_beam.testing.test_pipeline import TestPipeline as BeamTestPipeline
from apache_beam.testing.util import assert_that, equal_to

TEMPLATE_ROOT = Path(__file__).parent.parent / "template_files"
sys.path.insert(0, str(TEMPLATE_ROOT))

from dataflow_starter_kit.transforms.transform import ProcessElement  # noqa: E402
from dataflow_starter_kit.utils.observability import (  # noqa: E402
    ObservabilityConfig,
    configure_observability,
)


def test_observability_is_disabled_without_otlp_endpoint(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    monkeypatch.setenv("OTEL_SERVICE_NAME", "test-pipeline")
    monkeypatch.setenv("DEPLOYMENT_ENVIRONMENT", "test")

    config = ObservabilityConfig.from_env()

    assert config.endpoint is None
    assert config.service_name == "test-pipeline"
    assert config.environment == "test"
    assert configure_observability(config) is None


def test_process_element_keeps_valid_records_and_rejects_bad_input(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)

    with BeamTestPipeline() as pipeline:
        output = (
            pipeline
            | beam.Create(["Hamilton - 83.456", "bad-record", "Sainz - 80.567"])
            | beam.ParDo(ProcessElement())
        )
        assert_that(output, equal_to([83.456, 80.567]))
