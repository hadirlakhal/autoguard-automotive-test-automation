"""Combining requirements, test links and test results into a report.

Pure functions only: the pytest plugin collects the data, this module decides
the status of every requirement and renders the HTML / JSON output.
"""

from __future__ import annotations

import html
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path

from reqtrace.spec import Requirement


class Outcome(str, Enum):
    """Result of one test in the current run."""

    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"
    NOT_RUN = "not run"  # deselected (e.g. with -m or -k) or never reached


class Status(str, Enum):
    """Verification status of one requirement."""

    PASSED = "PASSED"  # every linked test ran and passed
    FAILED = "FAILED"  # at least one linked test failed
    INCOMPLETE = "INCOMPLETE"  # nothing failed, but some linked tests did not run
    NOT_COVERED = "NOT COVERED"  # no test is linked to the requirement


@dataclass(frozen=True)
class LinkedTest:
    nodeid: str
    outcome: Outcome


@dataclass(frozen=True)
class RequirementResult:
    requirement: Requirement
    tests: tuple[LinkedTest, ...]

    @property
    def status(self) -> Status:
        outcomes = {test.outcome for test in self.tests}
        if not outcomes:
            return Status.NOT_COVERED
        if Outcome.FAILED in outcomes:
            return Status.FAILED
        if outcomes == {Outcome.PASSED}:
            return Status.PASSED
        return Status.INCOMPLETE

    def count(self, outcome: Outcome) -> int:
        return sum(1 for test in self.tests if test.outcome is outcome)


@dataclass(frozen=True)
class TraceabilityReport:
    results: tuple[RequirementResult, ...]
    full_scope: bool
    collected_tests: int
    unlinked_tests: int
    generated_at: datetime

    def counts(self) -> dict[Status, int]:
        counts = dict.fromkeys(Status, 0)
        for result in self.results:
            counts[result.status] += 1
        return counts

    @property
    def uncovered(self) -> list[Requirement]:
        return [r.requirement for r in self.results if r.status is Status.NOT_COVERED]

    @property
    def verdict(self) -> Status:
        """Overall result: the most serious status of any requirement."""
        counts = self.counts()
        for status in (Status.FAILED, Status.NOT_COVERED, Status.INCOMPLETE):
            if counts[status]:
                return status
        return Status.PASSED

    def to_dict(self) -> dict:
        return {
            "generated_at": self.generated_at.isoformat(timespec="seconds"),
            "scope": "full" if self.full_scope else "partial",
            "verdict": self.verdict.value,
            "summary": {status.value: n for status, n in self.counts().items()},
            "collected_tests": self.collected_tests,
            "unlinked_tests": self.unlinked_tests,
            "requirements": [
                {
                    "id": r.requirement.req_id,
                    "area": r.requirement.area,
                    "title": r.requirement.title,
                    "status": r.status.value,
                    "tests": [{"nodeid": t.nodeid, "outcome": t.outcome.value} for t in r.tests],
                }
                for r in self.results
            ],
        }


def build_report(
    requirements: Mapping[str, Requirement],
    links: Mapping[str, Sequence[str]],
    outcomes: Mapping[str, Outcome],
    *,
    full_scope: bool,
    generated_at: datetime,
) -> TraceabilityReport:
    """Build the report.

    ``links`` maps every collected test (node ID) to the requirement IDs it
    verifies (possibly none). ``outcomes`` holds the results of the tests that
    actually ran; a linked test without an outcome counts as not run.
    """
    tests_per_requirement: dict[str, list[LinkedTest]] = {req_id: [] for req_id in requirements}
    for nodeid, req_ids in links.items():
        outcome = outcomes.get(nodeid, Outcome.NOT_RUN)
        for req_id in req_ids:
            tests_per_requirement[req_id].append(LinkedTest(nodeid, outcome))
    results = tuple(
        RequirementResult(requirement, tuple(tests_per_requirement[req_id]))
        for req_id, requirement in requirements.items()
    )
    return TraceabilityReport(
        results=results,
        full_scope=full_scope,
        collected_tests=len(links),
        unlinked_tests=sum(1 for req_ids in links.values() if not req_ids),
        generated_at=generated_at,
    )


# ------------------------------------------------------------------ output
#
# The HTML report is one self-contained file (no external CSS, fonts or
# scripts), so it can be attached to a CI run or sent by e-mail. Design rules:
#
# * Status colours are the four reserved status colours (good / critical /
#   warning / serious). A colour is never the only signal: every status also
#   has an icon and a text label, so the report works for colour-blind
#   readers, in print and in high-contrast mode.
# * Text always uses the text colours; status colours are only used for icons,
#   bars and tinted backgrounds.
# * Light and dark mode each have their own surface and text colours.
# * Everything works without JavaScript; the script only adds filtering,
#   search and "expand all".

# Per status: CSS class, icon, label shown in the report.
_STATUS_STYLE = {
    Status.PASSED: ("passed", "✓", "Passed"),
    Status.FAILED: ("failed", "✕", "Failed"),
    Status.INCOMPLETE: ("incomplete", "◐", "Incomplete"),
    Status.NOT_COVERED: ("not-covered", "○", "Not covered"),
}

_OUTCOME_STYLE = {
    Outcome.PASSED: ("passed", "✓"),
    Outcome.FAILED: ("failed", "✕"),
    Outcome.SKIPPED: ("skipped", "↷"),
    Outcome.NOT_RUN: ("not-run", "–"),
}

_STATUS_HELP = {
    Status.PASSED: "every linked test ran and passed",
    Status.FAILED: "at least one linked test failed",
    Status.INCOMPLETE: "nothing failed, but some linked tests were skipped or not selected",
    Status.NOT_COVERED: "no test is linked to the requirement",
}

_CSS = """
:root {
  --page: #f9f9f9; --surface: #ffffff; --ink: #191919; --ink-2: #666666;
  --line: #e7e7e7; --line-strong: #c2c2c2; --ring: rgba(11,11,11,.10);
  --good: #0aac23; --critical: #dc3c3d; --warning: #fbb315; --serious: #f18a59;
  --neutral: #c2c2c2;
  --good-bg: rgba(10,172,35,.10); --critical-bg: rgba(220,60,61,.10);
  --warning-bg: rgba(251,179,21,.16); --serious-bg: rgba(241,138,89,.14);
  --focus: #1f6feb;
}
@media (prefers-color-scheme: dark) {
  :root {
    --page: #0b0b0b; --surface: #191919; --ink: #efefef; --ink-2: #9c9c9c;
    --line: #303030; --line-strong: #474747; --ring: rgba(255,255,255,.10);
    --neutral: #474747;
    --good-bg: rgba(10,172,35,.18); --critical-bg: rgba(220,60,61,.20);
    --warning-bg: rgba(251,179,21,.16); --serious-bg: rgba(241,138,89,.18);
    --focus: #58a6ff;
  }
}
* { box-sizing: border-box; }
[hidden] { display: none !important; }
body { margin: 0; background: var(--page); color: var(--ink);
  font: 15px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
.page { max-width: 1180px; margin: 0 auto; padding: 32px 24px 48px; }
.eyebrow { margin: 0; color: var(--ink-2); font-size: 13px; font-weight: 600;
  letter-spacing: .04em; text-transform: uppercase; }
h1 { margin: 2px 0 4px; font-size: 26px; font-weight: 600; }
.meta { margin: 0; color: var(--ink-2); font-size: 13px; }
.card { background: var(--surface); border: 1px solid var(--ring); border-radius: 12px; }

/* status colours, used by badges, icons, bars and the verdict */
.passed { --c: var(--good); --c-bg: var(--good-bg); --c-on: #fff; }
.failed { --c: var(--critical); --c-bg: var(--critical-bg); --c-on: #fff; }
.incomplete, .skipped { --c: var(--warning); --c-bg: var(--warning-bg); --c-on: #0b0b0b; }
.not-covered { --c: var(--serious); --c-bg: var(--serious-bg); --c-on: #fff; }
.not-run { --c: var(--neutral); --c-bg: transparent; --c-on: var(--ink); }

.icon { display: inline-grid; place-items: center; flex: none; width: 18px; height: 18px;
  border-radius: 50%; background: var(--c); color: var(--c-on); font-size: 11px;
  font-weight: 700; line-height: 1; }

.verdict { display: flex; gap: 14px; align-items: center; margin: 20px 0 16px;
  padding: 14px 18px; border-left: 4px solid var(--c); background: var(--c-bg); }
.verdict .icon { width: 32px; height: 32px; font-size: 18px; }
.verdict strong { display: block; font-size: 17px; }
.verdict span.text { color: var(--ink-2); }

.overview { display: grid; grid-template-columns: minmax(260px, 1.1fr) 2fr; gap: 16px; }
.overview > .card { padding: 20px 22px; }
.hero { display: flex; align-items: baseline; gap: 8px; }
.hero b { font-size: 52px; font-weight: 600; line-height: 1; }
.hero span { font-size: 22px; color: var(--ink-2); }
.label { margin: 6px 0 0; color: var(--ink-2); }
.segbar { display: flex; gap: 2px; height: 8px; margin: 18px 0 12px; }
.segbar span { background: var(--c); border-radius: 4px; min-width: 4px; }
.legend { display: flex; flex-wrap: wrap; gap: 6px 16px; margin: 0; padding: 0;
  list-style: none; font-size: 13px; color: var(--ink-2); }
.legend li { display: flex; align-items: center; gap: 6px; }
.legend b { color: var(--ink); font-weight: 600; }
.label.sub { margin-top: 22px; padding-top: 14px; border-top: 1px solid var(--line); font-size: 13px; }
.segbar.thin { height: 4px; margin: 8px 0 10px; }
.swatch { width: 10px; height: 10px; border-radius: 3px; background: var(--c); }
.tiles { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
.tile { padding: 14px 16px; border: 1px solid var(--line); border-radius: 10px; }
.tile .label { margin: 0 0 4px; font-size: 13px; }
.tile b { font-size: 28px; font-weight: 600; }
.tile small { display: block; color: var(--ink-2); font-size: 12px; }
.areas { margin: 16px 0 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
  gap: 8px 14px; font-size: 13px; }
.areas div { display: flex; justify-content: space-between; gap: 8px;
  border-bottom: 1px solid var(--line); padding: 3px 0; }
.areas span { flex: none; color: var(--ink-2); font-variant-numeric: tabular-nums; white-space: nowrap; }

.note { margin: 16px 0 0; padding: 10px 14px; border-radius: 8px; background: var(--warning-bg);
  border: 1px solid var(--warning); }

.toolbar { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin: 28px 0 12px; }
.toolbar input { flex: 1 1 240px; min-width: 200px; padding: 8px 12px; font: inherit;
  color: var(--ink); background: var(--surface); border: 1px solid var(--line-strong);
  border-radius: 8px; }
.chip { display: inline-flex; align-items: center; gap: 6px; padding: 6px 12px; font: inherit;
  font-size: 13px; color: var(--ink); background: var(--surface);
  border: 1px solid var(--line-strong); border-radius: 999px; cursor: pointer; }
.chip[aria-pressed="true"] { border-color: var(--ink); box-shadow: inset 0 0 0 1px var(--ink); }
.chip .swatch { width: 8px; height: 8px; border-radius: 50%; }
.chip span.n { color: var(--ink-2); font-variant-numeric: tabular-nums; }
button:focus-visible, input:focus-visible, summary:focus-visible {
  outline: 2px solid var(--focus); outline-offset: 2px; }

table { width: 100%; border-collapse: collapse; overflow: hidden; }
th, td { padding: 10px 14px; text-align: left; vertical-align: top; }
thead th { font-size: 12px; font-weight: 600; letter-spacing: .03em; text-transform: uppercase;
  color: var(--ink-2); border-bottom: 1px solid var(--line-strong); }
tr.area-row th { padding-top: 18px; font-size: 13px; font-weight: 600; color: var(--ink);
  border-bottom: 1px solid var(--line); }
tr.area-row th span { float: right; color: var(--ink-2); font-weight: 400;
  font-variant-numeric: tabular-nums; }
tr.req td { border-bottom: 1px solid var(--line); }
tr.req:hover td { background: rgba(127,127,127,.05); }
td.id { white-space: nowrap; font: 600 13px/1.6 ui-monospace, "Cascadia Mono", Consolas, monospace; }
td.tests { width: 32%; }
td.st { width: 1%; white-space: nowrap; }
.badge { display: inline-flex; align-items: center; gap: 6px; padding: 2px 10px 2px 4px;
  border-radius: 999px; background: var(--c-bg); font-size: 13px; font-weight: 600; }
.mini { display: flex; gap: 2px; height: 4px; margin: 2px 0 6px; max-width: 220px; }
.mini span { background: var(--c); border-radius: 2px; min-width: 2px; }
details summary { cursor: pointer; color: var(--ink-2); font-size: 13px; }
details summary b { color: var(--ink); font-weight: 600; }
ul.tests { margin: 8px 0 0; padding: 0; list-style: none; font-size: 12.5px; }
ul.tests li { display: flex; gap: 8px; align-items: flex-start; padding: 3px 0; }
ul.tests .icon { width: 15px; height: 15px; font-size: 9px; margin-top: 2px; }
ul.tests code { font: 12px/1.5 ui-monospace, "Cascadia Mono", Consolas, monospace;
  word-break: break-all; }
ul.tests .file { color: var(--ink-2); }
td.title code { font: 13px ui-monospace, "Cascadia Mono", Consolas, monospace;
  padding: 1px 5px; border-radius: 4px; background: rgba(127,127,127,.14); }
.none { color: var(--ink-2); font-size: 13px; font-style: italic; }
.empty { padding: 24px; text-align: center; color: var(--ink-2); }

footer { margin-top: 28px; color: var(--ink-2); font-size: 13px; }
footer dl { display: grid; grid-template-columns: max-content 1fr; gap: 6px 14px; margin: 8px 0 0; }
footer dt { display: flex; align-items: center; gap: 6px; color: var(--ink); font-weight: 600; }
footer dd { margin: 0; }

.overview > * { min-width: 0; }
@media (max-width: 760px) {
  .page { padding: 20px 14px 36px; }
  .overview, .tiles { grid-template-columns: 1fr; }
  /* the table becomes a list of cards */
  table, tbody, tr, th, td { display: block; width: auto; }
  thead { display: none; }
  tr.req { padding: 10px 14px; border-bottom: 1px solid var(--line); }
  tr.req td { padding: 2px 0; border: 0; }
  td.tests, td.st { width: auto; }
  tr.area-row th { padding: 16px 14px 8px; }
}
@media print {
  body { background: #fff; }
  .toolbar { display: none; }
  .card { border-color: #ccc; }
  tr.req { break-inside: avoid; }
}
@media (forced-colors: active) {
  .icon, .segbar span, .mini span, .swatch { forced-color-adjust: none; }
}
"""

_SCRIPT = """
(() => {
  const rows = [...document.querySelectorAll("tr.req")];
  const groups = [...document.querySelectorAll("tbody.area")];
  const chips = [...document.querySelectorAll("[data-filter]")];
  const search = document.getElementById("search");
  const empty = document.getElementById("empty");
  let filter = "all";
  const apply = () => {
    const term = search.value.trim().toLowerCase();
    let shown = 0;
    for (const row of rows) {
      const ok = (filter === "all" || row.dataset.status === filter) &&
                 (!term || row.dataset.search.includes(term));
      row.hidden = !ok;
      if (ok) shown++;
    }
    for (const g of groups) g.hidden = !g.querySelector("tr.req:not([hidden])");
    empty.hidden = shown > 0;
  };
  for (const chip of chips) {
    chip.addEventListener("click", () => {
      filter = chip.dataset.filter;
      for (const c of chips) c.setAttribute("aria-pressed", String(c === chip));
      apply();
    });
  }
  search.addEventListener("input", apply);
  const toggle = document.getElementById("toggle");
  toggle.addEventListener("click", () => {
    const open = toggle.dataset.open !== "1";
    document.querySelectorAll("tr.req details").forEach(d => { d.open = open; });
    toggle.dataset.open = open ? "1" : "0";
    toggle.textContent = open ? "Collapse all" : "Expand all";
  });
  window.addEventListener("beforeprint", () => {
    document.querySelectorAll("details").forEach(d => { d.open = true; });
  });
})();
"""


def _esc(value: object) -> str:
    return html.escape(str(value), quote=True)


_INLINE_CODE = re.compile(r"`([^`]+)`")


def _rich(text: str) -> str:
    """Escape text and show Markdown `inline code` as code."""
    return _INLINE_CODE.sub(r"<code>\1</code>", _esc(text))


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def _percent(part: int, whole: int) -> str:
    return f"{round(100 * part / whole)} %" if whole else "–"


def _icon(css: str, glyph: str) -> str:
    return f'<span class="icon {css}" aria-hidden="true">{glyph}</span>'


def _badge(status: Status) -> str:
    css, glyph, label = _STATUS_STYLE[status]
    return f'<span class="badge {css}">{_icon(css, glyph)}{label}</span>'


def _verdict(report: TraceabilityReport) -> str:
    counts = report.counts()
    total = len(report.results)
    verdict = report.verdict
    if verdict is Status.PASSED:
        title = "All requirements verified"
        text = f"All {total} requirements are linked to tests, and every linked test passed."
    elif verdict is Status.FAILED:
        title = f"{_plural(counts[Status.FAILED], 'requirement')} failed"
        text = "At least one linked test failed. Check the requirements marked Failed."
    elif verdict is Status.NOT_COVERED:
        title = f"{_plural(counts[Status.NOT_COVERED], 'requirement')} without a test"
        text = "These requirements are not verified by any automated test."
    else:
        title = f"{_plural(counts[Status.INCOMPLETE], 'requirement')} incomplete"
        text = "Nothing failed, but some linked tests were skipped or not selected in this run."
    if verdict is not Status.PASSED:
        ids = [r.requirement.req_id for r in report.results if r.status is verdict]
        shown = ", ".join(ids[:6]) + (f" and {len(ids) - 6} more" if len(ids) > 6 else "")
        text = f"{text} ({shown})"
    css, glyph, _ = _STATUS_STYLE[verdict]
    return (
        f'<section class="verdict card {css}" role="status">{_icon(css, glyph)}'
        f'<div><strong>{_esc(title)}</strong><span class="text">{_esc(text)}</span></div></section>'
    )


def _overview(report: TraceabilityReport) -> str:
    counts = report.counts()
    total = len(report.results)
    passed = counts[Status.PASSED]
    segments = "".join(
        f'<span class="{_STATUS_STYLE[s][0]}" style="flex:{n}" '
        f'title="{_STATUS_STYLE[s][2]}: {n} ({_percent(n, total)})"></span>'
        for s, n in counts.items()
        if n
    )
    bar_label = ", ".join(f"{_STATUS_STYLE[s][2]} {n}" for s, n in counts.items())
    legend = "".join(
        f'<li><span class="swatch {_STATUS_STYLE[s][0]}"></span>{_STATUS_STYLE[s][2]} <b>{n}</b></li>'
        for s, n in counts.items()
    )
    linked = report.collected_tests - report.unlinked_tests
    links = sum(len(r.tests) for r in report.results)
    outcome_of = {t.nodeid: t.outcome for r in report.results for t in r.tests}
    test_counts = {o: sum(1 for v in outcome_of.values() if v is o) for o in Outcome}
    test_segments = "".join(
        f'<span class="{_OUTCOME_STYLE[o][0]}" style="flex:{n}" title="{o.value}: {n}"></span>'
        for o, n in test_counts.items()
        if n
    )
    test_legend = "".join(
        f'<li><span class="swatch {_OUTCOME_STYLE[o][0]}"></span>{o.value.capitalize()} <b>{n}</b></li>'
        for o, n in test_counts.items()
    )

    area_rows = "".join(
        f"<div>{_esc(area)}<span>{sum(r.status is Status.PASSED for r in rs)} / {len(rs)}</span></div>"
        for area, rs in _by_area(report).items()
    )
    return (
        '<section class="overview">'
        '<div class="card">'
        f'<div class="hero"><b>{passed}</b><span>/ {total}</span></div>'
        f'<p class="label">requirements verified ({_percent(passed, total)})</p>'
        f'<div class="segbar" role="img" aria-label="Requirement status: {bar_label}">{segments}</div>'
        f'<ul class="legend">{legend}</ul>'
        f'<p class="label sub">Results of the {len(outcome_of)} linked tests</p>'
        f'<div class="segbar thin" role="img" aria-label="Linked tests: '
        f'{", ".join(f"{o.value} {n}" for o, n in test_counts.items())}">{test_segments}</div>'
        f'<ul class="legend">{test_legend}</ul>'
        "</div>"
        '<div class="card">'
        '<div class="tiles">'
        f'<div class="tile"><p class="label">Collected tests</p><b>{report.collected_tests}</b>'
        "<small>in this run</small></div>"
        f'<div class="tile"><p class="label">Linked to a requirement</p><b>{linked}</b>'
        f"<small>{links} requirement links in total</small></div>"
        f'<div class="tile"><p class="label">Without a requirement</p><b>{report.unlinked_tests}</b>'
        "<small>not traced to any requirement</small></div>"
        "</div>"
        f'<div class="areas" aria-label="Verified requirements per area">{area_rows}</div>'
        "</div>"
        "</section>"
    )


def _by_area(report: TraceabilityReport) -> dict[str, list[RequirementResult]]:
    areas: dict[str, list[RequirementResult]] = {}
    for result in report.results:
        areas.setdefault(result.requirement.area or "Other", []).append(result)
    return areas


def _split_nodeid(nodeid: str) -> tuple[str, str]:
    file, sep, rest = nodeid.partition("::")
    return (file, rest.replace("::", " › ")) if sep else ("", nodeid)


def _tests_cell(result: RequirementResult) -> str:
    if not result.tests:
        return '<span class="none">No linked test</span>'
    total = len(result.tests)
    mini = "".join(
        f'<span class="{_OUTCOME_STYLE[o][0]}" style="flex:{result.count(o)}"></span>'
        for o in Outcome
        if result.count(o)
    )
    # Problems first: failed, skipped, not run, then passed.
    order = {Outcome.FAILED: 0, Outcome.SKIPPED: 1, Outcome.NOT_RUN: 2, Outcome.PASSED: 3}
    items = []
    for test in sorted(result.tests, key=lambda t: order[t.outcome]):
        css, glyph = _OUTCOME_STYLE[test.outcome]
        file, name = _split_nodeid(test.nodeid)
        items.append(
            f'<li title="{_esc(test.outcome.value)}">{_icon(css, glyph)}<span>'
            f'<code>{_esc(name)}</code><br><code class="file">{_esc(file)}</code>'
            f' · {_esc(test.outcome.value)}</span></li>'
        )
    return (
        f'<div class="mini" aria-hidden="true">{mini}</div>'
        f"<details{' open' if result.status is Status.FAILED else ''}>"
        f"<summary><b>{result.count(Outcome.PASSED)} / {total}</b> "
        f'{"test" if total == 1 else "tests"} passed</summary>'
        f'<ul class="tests">{"".join(items)}</ul></details>'
    )


def _table(report: TraceabilityReport) -> str:
    bodies = []
    for area, results in _by_area(report).items():
        verified = sum(r.status is Status.PASSED for r in results)
        rows = []
        for result in results:
            req = result.requirement
            search = " ".join([req.req_id, req.title, area, *(t.nodeid for t in result.tests)])
            rows.append(
                f'<tr class="req" data-status="{_STATUS_STYLE[result.status][0]}" '
                f'data-search="{_esc(search.lower())}">'
                f'<td class="id">{_esc(req.req_id)}</td><td class="title">{_rich(req.title)}</td>'
                f'<td class="tests">{_tests_cell(result)}</td>'
                f'<td class="st">{_badge(result.status)}</td></tr>'
            )
        bodies.append(
            f'<tbody class="area"><tr class="area-row"><th colspan="4">{_esc(area)}'
            f"<span>{verified} / {len(results)} verified</span></th></tr>{''.join(rows)}</tbody>"
        )
    return (
        '<div class="card"><table><thead><tr><th scope="col">ID</th>'
        '<th scope="col">Requirement</th><th scope="col">Verified by</th>'
        f'<th scope="col">Status</th></tr></thead>{"".join(bodies)}</table>'
        '<p class="empty" id="empty" hidden>No requirement matches the filter.</p></div>'
    )


def _toolbar(report: TraceabilityReport) -> str:
    counts = report.counts()
    chips = [
        f'<button class="chip" type="button" data-filter="all" aria-pressed="true">All '
        f'<span class="n">{len(report.results)}</span></button>'
    ]
    for status, n in counts.items():
        css, _, label = _STATUS_STYLE[status]
        chips.append(
            f'<button class="chip" type="button" data-filter="{css}" aria-pressed="false">'
            f'<span class="swatch {css}"></span>{label} <span class="n">{n}</span></button>'
        )
    return (
        '<div class="toolbar" role="search">'
        '<input id="search" type="search" placeholder="Search requirement, ID or test…" '
        'aria-label="Search requirements">'
        f'{"".join(chips)}'
        '<button class="chip" type="button" id="toggle">Expand all</button></div>'
    )


def render_html(report: TraceabilityReport) -> str:
    generated = report.generated_at.strftime("%Y-%m-%d %H:%M:%S %Z").strip()
    scope = "full test suite" if report.full_scope else "partial run"
    scope_note = (
        ""
        if report.full_scope
        else '<p class="note"><b>Partial run.</b> Only some tests were selected, so requirements '
        "verified by other tests may show as Not covered or Incomplete. Run the full suite for "
        "a complete result.</p>"
    )
    help_items = "".join(
        f"<dt>{_badge(s)}</dt><dd>{_esc(text)}</dd>" for s, text in _STATUS_HELP.items()
    )
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta name="color-scheme" content="light dark">'
        "<title>Requirements traceability report</title>"
        f"<style>{_CSS}</style></head><body><main class=\"page\">"
        '<header><p class="eyebrow">Test report</p>'
        "<h1>Requirements traceability</h1>"
        f'<p class="meta">Generated {_esc(generated)} · {scope} · '
        f"{_plural(len(report.results), 'requirement')} · "
        f"{_plural(report.collected_tests, 'collected test')}</p></header>"
        f"{_verdict(report)}{scope_note}{_overview(report)}"
        f"{_toolbar(report)}{_table(report)}"
        "<footer><b>How to read the status</b>"
        f"<dl>{help_items}</dl>"
        "<p>A test can verify several requirements. A requirement is Failed as soon as one of "
        "its linked tests fails (conservative rule).</p></footer>"
        f"</main><script>{_SCRIPT}</script></body></html>\n"
    )


def write_reports(report: TraceabilityReport, html_path: Path) -> Path:
    """Write the HTML report and a JSON file next to it. Returns the JSON path."""
    html_path.parent.mkdir(parents=True, exist_ok=True)
    html_path.write_text(render_html(report), encoding="utf-8")
    json_path = html_path.with_suffix(".json")
    json_path.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    return json_path
