"""Pytest plugin: requirements traceability.

Activate it from a ``conftest.py`` (``pytest_plugins = ["reqtrace.plugin"]``)
and point it at the specification in the pytest configuration::

    [pytest]
    requirements_file = docs/requirements.md
    traceability_report = reports/traceability.html   # optional, this is the default

Link tests to requirements with a marker (on functions, classes, modules or
``pytest.param``)::

    @pytest.mark.requirement("REQ-SAF-01")
    def test_camera_failure_keeps_vehicle_locked(): ...

What the plugin checks:

* A marker that names an unknown requirement, or no requirement at all, stops
  the run with a usage error (typos never go unnoticed).
* After the run, an HTML and a JSON report are written.
* In a full run (the configured ``testpaths``, no ``--lf``), a requirement
  without any linked test fails the run, even if every test passed.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest

from reqtrace.report import Outcome, Status, TraceabilityReport, build_report, write_reports
from reqtrace.spec import Requirement, SpecError, load_requirements

INI_SPEC = "requirements_file"
INI_REPORT = "traceability_report"
DEFAULT_REPORT = "reports/traceability.html"
PLUGIN_NAME = "reqtrace"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addini(
        INI_SPEC,
        "Markdown file with the requirements table; enables traceability reporting",
        default="",
    )
    parser.addini(
        INI_REPORT,
        "path of the HTML traceability report (a .json file is written next to it)",
        default=DEFAULT_REPORT,
    )


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "requirement(*ids): the requirement(s) this test verifies, e.g. 'REQ-ACC-01'"
    )
    spec = config.getini(INI_SPEC)
    if not spec:
        return
    try:
        requirements = load_requirements(config.rootpath / spec)
    except SpecError as exc:
        raise pytest.UsageError(f"traceability: {exc}") from exc
    config.pluginmanager.register(TraceabilityPlugin(config, requirements), PLUGIN_NAME)


class TraceabilityPlugin:
    """Collects links and outcomes during one session and writes the report."""

    def __init__(self, config: pytest.Config, requirements: dict[str, Requirement]) -> None:
        self._config = config
        self._requirements = requirements
        self._links: dict[str, tuple[str, ...]] = {}
        self._outcomes: dict[str, Outcome] = {}
        self._collected = False
        self._report_path = config.rootpath / config.getini(INI_REPORT)
        self._write_error: str | None = None
        self.report: TraceabilityReport | None = None

    # Runs before -m / -k deselection, so the links always cover every collected test.
    @pytest.hookimpl(tryfirst=True)
    def pytest_collection_modifyitems(self, items: list[pytest.Item]) -> None:
        errors = []
        for item in items:
            req_ids: list[str] = []
            for mark in item.iter_markers("requirement"):
                if not mark.args:
                    errors.append(f"{item.nodeid}: requirement marker without an ID")
                for arg in mark.args:
                    if not isinstance(arg, str) or arg not in self._requirements:
                        errors.append(f"{item.nodeid}: unknown requirement {arg!r}")
                    elif arg not in req_ids:
                        req_ids.append(arg)
            self._links[item.nodeid] = tuple(req_ids)
        if errors:
            raise pytest.UsageError(
                "traceability: invalid requirement links:\n  " + "\n  ".join(errors)
            )
        self._collected = True

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if self._outcomes.get(report.nodeid) is Outcome.FAILED:
            return  # a failure in any phase is final
        if report.failed:
            outcome = Outcome.FAILED
        elif report.skipped:
            outcome = Outcome.SKIPPED
        elif report.when == "call":
            outcome = Outcome.PASSED
        else:
            return
        self._outcomes[report.nodeid] = outcome

    def pytest_sessionfinish(self, session: pytest.Session) -> None:
        if not self._collected:
            return
        self.report = build_report(
            self._requirements,
            self._links,
            self._outcomes,
            full_scope=self._is_full_scope(),
            generated_at=datetime.now(timezone.utc),
        )
        try:
            write_reports(self.report, self._report_path)
        except OSError as exc:
            self._write_error = f"cannot write {self._report_path}: {exc}"
        problem = self._write_error is not None or (
            self.report.full_scope and self.report.uncovered
        )
        if problem and session.exitstatus == pytest.ExitCode.OK:
            session.exitstatus = pytest.ExitCode.TESTS_FAILED

    def pytest_terminal_summary(self, terminalreporter) -> None:
        report = self.report
        if report is None:
            return
        tr = terminalreporter
        tr.write_sep("-", "requirements traceability")
        counts = report.counts()
        tr.write_line(
            f"{len(report.results)} requirements: "
            + ", ".join(f"{n} {status.value.lower()}" for status, n in counts.items())
        )
        # A partial run leaves many requirements untested by design: only list failures there.
        listed = (Status.FAILED,) if not report.full_scope else tuple(set(Status) - {Status.PASSED})
        for result in report.results:
            if result.status in listed:
                req = result.requirement
                tr.write_line(f"  {result.status.value:<12} {req.req_id}  {req.title}")
        if not report.full_scope:
            tr.write_line(
                "partial run: only failed requirements are listed; run the full suite to check "
                "that every requirement has a test"
            )
        elif report.uncovered:
            ids = ", ".join(req.req_id for req in report.uncovered)
            tr.write_line(f"FAILED: requirements without any test: {ids}", red=True, bold=True)
        if self._write_error is not None:
            tr.write_line(f"FAILED: {self._write_error}", red=True, bold=True)
        else:
            tr.write_line(f"report: {_display(self._report_path, self._config.rootpath)}")

    def _is_full_scope(self) -> bool:
        config = self._config
        return config.args_source is pytest.Config.ArgsSource.TESTPATHS and not config.getoption(
            "lf", False
        )


def _display(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)
