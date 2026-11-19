from __future__ import annotations

import pytest

from erboard.report.factory import create_report_renderer
from erboard.report.formats import ReportFormat
from erboard.report.json import JsonReportRenderer
from erboard.report.text import TextReportRenderer


def test_create_text_renderer() -> None:
    renderer = create_report_renderer(ReportFormat.TEXT)

    assert isinstance(renderer, TextReportRenderer)


def test_create_json_renderer() -> None:
    renderer = create_report_renderer(ReportFormat.JSON)

    assert isinstance(renderer, JsonReportRenderer)


def test_create_renderer_unsupported_format() -> None:
    with pytest.raises(ValueError, match="Unsupported report format"):
        create_report_renderer("xml")  # type: ignore[arg-type]
