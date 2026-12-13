"""reqtrace - requirements traceability for pytest.

Links automated tests to written requirements and reports, after every test
run, which requirements are proven by passing tests.

* Requirements live in a Markdown file (one table row per requirement).
* Tests declare what they verify with ``@pytest.mark.requirement("REQ-...")``.
* The pytest plugin (:mod:`reqtrace.plugin`) writes an HTML and a JSON report
  and fails a full test run when a requirement has no test at all.

This package is test tooling. It is independent of the AutoGuard system code.
"""

from reqtrace.report import Outcome, RequirementResult, Status, TraceabilityReport, build_report
from reqtrace.spec import Requirement, SpecError, load_requirements, parse_requirements

__all__ = [
    "Outcome",
    "Requirement",
    "RequirementResult",
    "SpecError",
    "Status",
    "TraceabilityReport",
    "build_report",
    "load_requirements",
    "parse_requirements",
]
