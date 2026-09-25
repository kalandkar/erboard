from __future__ import annotations

from erb.report.formats import ReportFormat
from erb.report.json import JsonReportRenderer
from erb.report.renderer import ReportRenderer
from erb.report.text import TextReportRenderer


def create_report_renderer(report_format: ReportFormat) -> ReportRenderer:
    if report_format == ReportFormat.TEXT:
        return TextReportRenderer()

    if report_format == ReportFormat.JSON:
        return JsonReportRenderer()

    raise ValueError(
        f"Unsupported report format: {report_format}",
    )
