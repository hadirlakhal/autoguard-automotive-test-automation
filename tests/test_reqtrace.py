"""Tests of the requirements traceability tool (src/reqtrace).

The parser and the report are pure functions and are tested directly. The
pytest plugin is tested with ``pytester``: each test writes a tiny project
(requirements file + test file) and runs pytest on it in-process.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from reqtrace import plugin
from reqtrace.report import (
    Outcome,
    RequirementResult,
    Status,
    build_report,
    render_html,
    write_reports,
)
from reqtrace.spec import Requirement, SpecError, load_requirements, parse_requirements

pytestmark = [pytest.mark.unit, pytest.mark.requirement("REQ-TRC-01")]

SPEC = """\
# Test specification

Some text that is not a requirement.

## Area A

| ID | Requirement |
|----|-------------|
| REQ-AA-01 | First requirement. |

## Area B

| ID | Requirement | Note |
|----|-------------|------|
| REQ-BB-01 | Second requirement. | extra column |
"""

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
REQ_A = Requirement("REQ-AA-01", "First requirement.", "Area A")
REQ_B = Requirement("REQ-BB-01", "Second requirement.", "Area B")


# ------------------------------------------------------------------- spec


class TestSpecParsing:
    def test_requirements_with_area_and_title(self) -> None:
        assert parse_requirements(SPEC) == {"REQ-AA-01": REQ_A, "REQ-BB-01": REQ_B}

    def test_row_before_any_heading_has_empty_area(self) -> None:
        reqs = parse_requirements("| REQ-AA-01 | Text |")
        assert reqs["REQ-AA-01"].area == ""

    def test_shipped_specification_is_valid(self) -> None:
        reqs = load_requirements(Path(__file__).parents[1] / "docs" / "requirements.md")
        assert "REQ-TRC-01" in reqs
        assert all(req.area for req in reqs.values())

    @pytest.mark.negative
    @pytest.mark.parametrize(
        ("text", "message"),
        [
            ("| REQ-1 | Bad ID |", "invalid requirement ID 'REQ-1'"),
            ("| REQ-AA-01 |  |", "REQ-AA-01 has no description"),
            ("| REQ-AA-01 | One |\n| REQ-AA-01 | Two |", "line 2: duplicate requirement ID"),
            ("# Only a heading\n\n| ID | Requirement |", "no requirements found"),
        ],
        ids=["bad-id", "no-description", "duplicate", "empty"],
    )
    def test_invalid_specification(self, text: str, message: str) -> None:
        with pytest.raises(SpecError, match=message):
            parse_requirements(text)

    @pytest.mark.negative
    def test_missing_file(self, tmp_path: Path) -> None:
        with pytest.raises(SpecError, match="cannot read requirements file"):
            load_requirements(tmp_path / "missing.md")

    @pytest.mark.negative
    def test_error_names_the_file(self, tmp_path: Path) -> None:
        path = tmp_path / "reqs.md"
        path.write_text("nothing here", encoding="utf-8")
        with pytest.raises(SpecError, match=r"^reqs\.md: no requirements found"):
            load_requirements(path)


# ----------------------------------------------------------------- report


def _report(links, outcomes, full_scope=True):
    return build_report(
        {"REQ-AA-01": REQ_A, "REQ-BB-01": REQ_B},
        links,
        outcomes,
        full_scope=full_scope,
        generated_at=NOW,
    )


class TestReport:
    @pytest.mark.parametrize(
        ("outcomes", "expected"),
        [
            ([], Status.NOT_COVERED),
            ([Outcome.PASSED], Status.PASSED),
            ([Outcome.PASSED, Outcome.PASSED], Status.PASSED),
            ([Outcome.PASSED, Outcome.FAILED], Status.FAILED),
            ([Outcome.SKIPPED, Outcome.FAILED], Status.FAILED),
            ([Outcome.PASSED, Outcome.SKIPPED], Status.INCOMPLETE),
            ([Outcome.PASSED, Outcome.NOT_RUN], Status.INCOMPLETE),
        ],
        ids=["no-tests", "one-passed", "all-passed", "one-failed", "failed-wins",
             "skipped", "not-run"],
    )
    def test_requirement_status(self, outcomes, expected) -> None:
        links = {f"t{i}": ["REQ-AA-01"] for i in range(len(outcomes))}
        results = {f"t{i}": outcome for i, outcome in enumerate(outcomes)}
        report = _report(links, results)
        assert report.results[0].status is expected

    def test_test_without_outcome_counts_as_not_run(self) -> None:
        report = _report({"t1": ["REQ-AA-01"]}, {})
        assert report.results[0].tests[0].outcome is Outcome.NOT_RUN

    def test_summary_counts(self) -> None:
        report = _report(
            {"t1": ["REQ-AA-01"], "t2": [], "t3": []}, {"t1": Outcome.PASSED, "t2": Outcome.PASSED}
        )
        assert report.counts() == {
            Status.PASSED: 1, Status.FAILED: 0, Status.INCOMPLETE: 0, Status.NOT_COVERED: 1,
        }
        assert report.uncovered == [REQ_B]
        assert (report.collected_tests, report.unlinked_tests) == (3, 2)

    def test_one_test_can_verify_several_requirements(self) -> None:
        report = _report({"t1": ["REQ-AA-01", "REQ-BB-01"]}, {"t1": Outcome.PASSED})
        assert [r.status for r in report.results] == [Status.PASSED, Status.PASSED]

    def test_to_dict(self) -> None:
        data = _report({"t1": ["REQ-AA-01"]}, {"t1": Outcome.PASSED}, full_scope=False).to_dict()
        assert data["generated_at"] == "2026-12-01T12:00:00+00:00"
        assert data["scope"] == "partial"
        assert data["summary"] == {"PASSED": 1, "FAILED": 0, "INCOMPLETE": 0, "NOT COVERED": 1}
        assert data["requirements"][0] == {
            "id": "REQ-AA-01",
            "area": "Area A",
            "title": "First requirement.",
            "status": "PASSED",
            "tests": [{"nodeid": "t1", "outcome": "passed"}],
        }

    def test_result_count(self) -> None:
        result = RequirementResult(REQ_A, ())
        assert result.count(Outcome.PASSED) == 0


class TestHtmlOutput:
    def test_contains_requirements_and_tests(self) -> None:
        nodeid = "tests/t.py::TestX::test_one[a]"
        page = render_html(_report({nodeid: ["REQ-AA-01"]}, {nodeid: Outcome.PASSED}))
        assert "REQ-AA-01" in page and "First requirement." in page
        assert "<code>TestX › test_one[a]</code><br><code class=\"file\">tests/t.py</code>" in page
        assert "<b>1 / 1</b> test passed" in page
        assert "No linked test" in page  # REQ-BB-01
        assert "<b>1</b><span>/ 2</span>" in page  # hero figure: 1 of 2 verified
        assert "requirements verified (50 %)" in page
        assert "Area A<span>1 / 1 verified</span>" in page
        assert "Partial run" not in page

    def test_test_counts_and_plural(self) -> None:
        links = {"t1": ["REQ-AA-01"], "t2": ["REQ-AA-01"]}
        page = render_html(_report(links, {"t1": Outcome.PASSED, "t2": Outcome.SKIPPED}))
        assert "<b>1 / 2</b> tests passed" in page
        assert '<code>t1</code><br><code class="file"></code>' in page  # node ID without file
        assert 'title="skipped"' in page

    @pytest.mark.parametrize(
        ("outcomes", "title", "css"),
        [
            ({"t1": Outcome.PASSED, "t2": Outcome.PASSED}, "All requirements verified", "passed"),
            ({"t1": Outcome.FAILED, "t2": Outcome.FAILED}, "2 requirements failed", "failed"),
            ({"t1": Outcome.PASSED}, "1 requirement incomplete", "incomplete"),
        ],
        ids=["passed", "failed", "incomplete"],
    )
    def test_verdict_banner(self, outcomes, title, css) -> None:
        links = {"t1": ["REQ-AA-01"], "t2": ["REQ-BB-01"]}
        page = render_html(_report(links, outcomes))
        assert f'<section class="verdict card {css}" role="status">' in page
        assert f"<strong>{title}</strong>" in page

    def test_failed_requirement_is_opened_with_failures_first(self) -> None:
        links = {"t_ok": ["REQ-AA-01"], "t_bad": ["REQ-AA-01"], "t_b": ["REQ-BB-01"]}
        outcomes = {"t_ok": Outcome.PASSED, "t_bad": Outcome.FAILED, "t_b": Outcome.PASSED}
        page = render_html(_report(links, outcomes))
        assert page.count("<details open>") == 1  # only the failed requirement
        assert page.index("<code>t_bad</code>") < page.index("<code>t_ok</code>")
        assert "Check the requirements marked Failed. (REQ-AA-01)" in page

    def test_banner_lists_at_most_six_ids(self) -> None:
        reqs = {f"REQ-AA-{i:02}": Requirement(f"REQ-AA-{i:02}", "x", "A") for i in range(1, 9)}
        report = build_report(reqs, {}, {}, full_scope=True, generated_at=NOW)
        page = render_html(report)
        assert "(REQ-AA-01, REQ-AA-02, REQ-AA-03, REQ-AA-04, REQ-AA-05, REQ-AA-06 and 2 more)" in page

    def test_linked_test_results_bar(self) -> None:
        links = {"t1": ["REQ-AA-01", "REQ-BB-01"], "t2": ["REQ-AA-01"], "t3": []}
        page = render_html(_report(links, {"t1": Outcome.PASSED, "t2": Outcome.SKIPPED}))
        assert "Results of the 2 linked tests" in page  # t1 counted once, t3 not linked
        assert 'aria-label="Linked tests: passed 1, failed 0, skipped 1, not run 0"' in page

    def test_verdict_banner_not_covered(self) -> None:
        page = render_html(_report({"t1": ["REQ-AA-01"]}, {"t1": Outcome.PASSED}))
        assert "<strong>1 requirement without a test</strong>" in page

    def test_every_status_has_icon_and_label(self) -> None:
        page = render_html(_report({}, {}))
        for label in ("Passed", "Failed", "Incomplete", "Not covered"):
            assert f'data-filter="{label.lower().replace(" ", "-")}"' in page
            assert f"</span>{label}</span>" in page  # badge: icon + text in the legend

    def test_inline_code_in_requirement_text(self) -> None:
        req = Requirement("REQ-AA-01", "Deny with `CAMERA_ERROR`.", "")
        report = build_report({req.req_id: req}, {}, {}, full_scope=True, generated_at=NOW)
        page = render_html(report)
        assert "Deny with <code>CAMERA_ERROR</code>." in page
        assert "Other<span>0 / 1 verified</span>" in page  # no area heading

    def test_empty_specification_does_not_divide_by_zero(self) -> None:
        report = build_report({}, {}, {}, full_scope=True, generated_at=NOW)
        assert "requirements verified (–)" in render_html(report)

    def test_partial_run_note(self) -> None:
        assert "Partial run." in render_html(_report({}, {}, full_scope=False))

    def test_text_is_escaped(self) -> None:
        evil = Requirement("REQ-AA-01", "<script>alert(1)</script>", "A & B")
        report = build_report({evil.req_id: evil}, {}, {}, full_scope=True, generated_at=NOW)
        page = render_html(report)
        assert "<script>alert" not in page
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page and "A &amp; B" in page

    def test_generated_time_is_shown_in_utc(self) -> None:
        assert "Generated 2026-12-01 12:00:00 UTC" in render_html(_report({}, {}))

    def test_report_is_self_contained(self) -> None:
        page = render_html(_report({}, {}))
        assert "http://" not in page and "https://" not in page and "src=" not in page

    def test_verdict_in_json(self) -> None:
        assert _report({}, {}).to_dict()["verdict"] == "NOT COVERED"
    def test_write_reports_creates_html_and_json(self, tmp_path: Path) -> None:
        html_path = tmp_path / "nested" / "dir" / "trace.html"
        json_path = write_reports(_report({}, {}), html_path)
        assert html_path.read_text(encoding="utf-8").startswith("<!DOCTYPE html>")
        assert json_path == tmp_path / "nested" / "dir" / "trace.json"
        assert json.loads(json_path.read_text(encoding="utf-8"))["scope"] == "full"


# ----------------------------------------------------------------- plugin

PLUGIN_SPEC = """\
## Area A

| ID | Requirement |
|----|-------------|
| REQ-AA-01 | First requirement. |
| REQ-AA-02 | Second requirement. |
"""


@pytest.fixture
def project(pytester: pytest.Pytester) -> pytest.Pytester:
    """A small project with two requirements and the plugin configured."""
    pytester.makeini("[pytest]\ntestpaths = .\nrequirements_file = reqs.md\n")
    pytester.makefile(".md", reqs=PLUGIN_SPEC)
    return pytester


def run(pytester: pytest.Pytester, *args: str) -> pytest.RunResult:
    return pytester.runpytest(*args, plugins=[plugin])


def trace_json(pytester: pytest.Pytester) -> dict:
    return json.loads((pytester.path / "reports" / "traceability.json").read_text(encoding="utf-8"))


def statuses(pytester: pytest.Pytester) -> dict[str, str]:
    return {r["id"]: r["status"] for r in trace_json(pytester)["requirements"]}


class TestPlugin:
    def test_all_requirements_verified(self, project: pytest.Pytester) -> None:
        project.makepyfile(
            test_one="""
            import pytest

            @pytest.mark.requirement("REQ-AA-01")
            def test_a():
                pass

            @pytest.mark.requirement("REQ-AA-02")
            class TestB:
                @pytest.mark.requirement("REQ-AA-02", "REQ-AA-01")
                def test_b(self):
                    pass
            """
        )
        result = run(project)

        assert result.ret == pytest.ExitCode.OK
        result.stdout.fnmatch_lines([
            "*requirements traceability*",
            "2 requirements: 2 passed, 0 failed, 0 incomplete, 0 not covered",
            "report: reports/traceability.html",
        ])
        assert statuses(project) == {"REQ-AA-01": "PASSED", "REQ-AA-02": "PASSED"}
        links = {r["id"]: len(r["tests"]) for r in trace_json(project)["requirements"]}
        assert links == {"REQ-AA-01": 2, "REQ-AA-02": 1}  # class + method marker counted once
        assert (project.path / "reports" / "traceability.html").is_file()

    @pytest.mark.negative
    def test_full_run_fails_on_requirement_without_test(self, project: pytest.Pytester) -> None:
        project.makepyfile(
            test_one="""
            import pytest

            @pytest.mark.requirement("REQ-AA-01")
            def test_a():
                pass
            """
        )
        result = run(project)

        assert result.ret == pytest.ExitCode.TESTS_FAILED
        result.assert_outcomes(passed=1)
        result.stdout.fnmatch_lines([
            "  NOT COVERED  REQ-AA-02  Second requirement.",
            "FAILED: requirements without any test: REQ-AA-02",
        ])

    def test_partial_run_does_not_fail_on_missing_links(self, project: pytest.Pytester) -> None:
        project.makepyfile(test_one="def test_a():\n    pass\n")
        result = run(project, "test_one.py")

        assert result.ret == pytest.ExitCode.OK
        result.stdout.fnmatch_lines(["partial run: *"])
        assert trace_json(project)["scope"] == "partial"
        assert trace_json(project)["unlinked_tests"] == 1

    @pytest.mark.negative
    def test_partial_run_lists_only_failed_requirements(self, project: pytest.Pytester) -> None:
        project.makepyfile(
            test_one="""
            import pytest

            @pytest.mark.requirement("REQ-AA-01")
            def test_a():
                assert False
            """
        )
        result = run(project, "test_one.py")

        assert result.ret == pytest.ExitCode.TESTS_FAILED
        result.stdout.fnmatch_lines(["  FAILED       REQ-AA-01  First requirement."])
        result.stdout.no_fnmatch_line("*NOT COVERED  REQ-AA-02*")

    def test_last_failed_run_is_partial(self, project: pytest.Pytester) -> None:
        project.makepyfile(test_one="def test_a():\n    pass\n")
        assert run(project, "--lf").ret == pytest.ExitCode.OK
        assert trace_json(project)["scope"] == "partial"

    @pytest.mark.negative
    def test_failures_in_every_phase(self, project: pytest.Pytester) -> None:
        project.makepyfile(
            test_one="""
            import pytest

            @pytest.fixture
            def broken_setup():
                raise RuntimeError("setup")

            @pytest.fixture
            def broken_teardown():
                yield
                raise RuntimeError("teardown")

            @pytest.mark.requirement("REQ-AA-01")
            def test_call():
                assert False

            @pytest.mark.requirement("REQ-AA-01")
            def test_setup(broken_setup):
                pass

            @pytest.mark.requirement("REQ-AA-01")
            def test_teardown(broken_teardown):
                pass
            """
        )
        result = run(project)

        assert result.ret == pytest.ExitCode.TESTS_FAILED
        outcomes = {t["nodeid"].split("::")[1]: t["outcome"] for t in trace_json(project)["requirements"][0]["tests"]}
        assert outcomes == {"test_call": "failed", "test_setup": "failed", "test_teardown": "failed"}
        assert statuses(project) == {"REQ-AA-01": "FAILED", "REQ-AA-02": "NOT COVERED"}

    def test_skipped_and_deselected_tests_make_requirement_incomplete(
        self, project: pytest.Pytester
    ) -> None:
        project.makepyfile(
            test_one="""
            import pytest

            @pytest.mark.requirement("REQ-AA-01")
            def test_runs():
                pass

            @pytest.mark.skip(reason="not today")
            @pytest.mark.requirement("REQ-AA-01")
            def test_skipped():
                pass

            @pytest.mark.requirement("REQ-AA-02")
            def test_deselected():
                pass
            """
        )
        result = run(project, "-k", "not deselected")

        assert result.ret == pytest.ExitCode.OK  # nothing uncovered: links exist for both
        assert statuses(project) == {"REQ-AA-01": "INCOMPLETE", "REQ-AA-02": "INCOMPLETE"}
        tests = trace_json(project)["requirements"][1]["tests"]
        assert tests[0]["outcome"] == "not run"

    def test_link_on_a_single_parameter(self, project: pytest.Pytester) -> None:
        project.makepyfile(
            test_one="""
            import pytest

            @pytest.mark.parametrize("x", [
                pytest.param(1, marks=pytest.mark.requirement("REQ-AA-01")),
                pytest.param(2, marks=pytest.mark.requirement("REQ-AA-02")),
                3,
            ])
            def test_x(x):
                pass
            """
        )
        assert run(project).ret == pytest.ExitCode.OK
        data = trace_json(project)
        assert [r["tests"][0]["nodeid"] for r in data["requirements"]] == [
            "test_one.py::test_x[1]", "test_one.py::test_x[2]",
        ]
        assert data["unlinked_tests"] == 1

    @pytest.mark.negative
    def test_invalid_links_stop_the_run(self, project: pytest.Pytester) -> None:
        project.makepyfile(
            test_one="""
            import pytest

            @pytest.mark.requirement("REQ-ZZ-99")
            def test_typo():
                pass

            @pytest.mark.requirement()
            def test_empty():
                pass

            @pytest.mark.requirement(42)
            def test_number():
                pass
            """
        )
        result = run(project)

        assert result.ret == pytest.ExitCode.USAGE_ERROR
        result.stderr.fnmatch_lines([
            "*traceability: invalid requirement links:",
            "*test_one.py::test_typo: unknown requirement 'REQ-ZZ-99'",
            "*test_one.py::test_empty: requirement marker without an ID",
            "*test_one.py::test_number: unknown requirement 42",
        ])
        assert not (project.path / "reports").exists()

    @pytest.mark.negative
    def test_missing_specification_is_a_usage_error(self, pytester: pytest.Pytester) -> None:
        pytester.makeini("[pytest]\nrequirements_file = docs/missing.md\n")
        pytester.makepyfile(test_one="def test_a():\n    pass\n")
        result = run(pytester)

        assert result.ret == pytest.ExitCode.USAGE_ERROR
        result.stderr.fnmatch_lines(["*traceability: cannot read requirements file*missing.md*"])

    def test_plugin_is_inactive_without_specification(self, pytester: pytest.Pytester) -> None:
        pytester.makepyfile(
            test_one="""
            import pytest

            @pytest.mark.requirement("ANY-ID")
            def test_a():
                pass
            """
        )
        result = run(pytester, "--strict-markers")

        assert result.ret == pytest.ExitCode.OK  # marker is registered, nothing is checked
        assert "requirements traceability" not in result.stdout.str()
        assert not (pytester.path / "reports").exists()

    @pytest.mark.negative
    def test_report_that_cannot_be_written_fails_the_run(self, project: pytest.Pytester) -> None:
        project.makepyfile(
            test_one="""
            import pytest

            @pytest.mark.requirement("REQ-AA-01", "REQ-AA-02")
            def test_a():
                pass
            """
        )
        (project.path / "reports" / "traceability.html").mkdir(parents=True)  # a directory
        result = run(project)

        assert result.ret == pytest.ExitCode.TESTS_FAILED
        result.stdout.fnmatch_lines(["FAILED: cannot write *traceability.html*"])

    def test_report_path_outside_the_project(
        self, project: pytest.Pytester, tmp_path_factory: pytest.TempPathFactory
    ) -> None:
        target = tmp_path_factory.mktemp("elsewhere") / "trace.html"
        project.makeini(
            "[pytest]\ntestpaths = .\nrequirements_file = reqs.md\n"
            f"traceability_report = {target.as_posix()}\n"
        )
        project.makepyfile(
            test_one="""
            import pytest

            @pytest.mark.requirement("REQ-AA-01", "REQ-AA-02")
            def test_a():
                pass
            """
        )
        result = run(project)

        assert result.ret == pytest.ExitCode.OK
        assert target.is_file()
        result.stdout.fnmatch_lines([f"report: {target}"])
