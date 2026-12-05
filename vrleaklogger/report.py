"""Build the dashboard page. The same HTML serves the live view (assets inlined, data fetched
from the local API) and the exported report (assets and data inlined into one file)."""

import json
from pathlib import Path

from . import analysis

WEB = Path(__file__).parent / "web"
REPORT_POINTS = 1500
ANALYSIS_POINTS = 360


def _read(name):
    return (WEB / name).read_text(encoding="utf-8")


def _json_for_script(obj):
    # "</" must not appear inside an inline <script>.
    return json.dumps(obj, separators=(",", ":")).replace("</", "<\\/")


def page(embedded=None):
    html = _read("index.html")
    html = html.replace("/*__CSS__*/", _read("vendor/uPlot.min.css") + _read("style.css"))
    html = html.replace("/*__UPLOT__*/", _read("vendor/uPlot.iife.min.js").replace("</", "<\\/"))
    html = html.replace("/*__APP__*/", _read("app.js"))
    data = "null" if embedded is None else _json_for_script(embedded)
    return html.replace("/*__DATA__*/null", data)


def run_analysis(store):
    return analysis.analyze(store.export(max_points=ANALYSIS_POINTS))


def build(store):
    """Self-contained HTML report for a session."""
    return page({"data": store.export(max_points=REPORT_POINTS), "analysis": run_analysis(store)})


def write(store, path):
    Path(path).write_text(build(store), encoding="utf-8")
    return path
