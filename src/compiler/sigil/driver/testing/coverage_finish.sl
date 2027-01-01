# The end of a run with coverage: its reports and its minimums (SEP-122).
from compiler_diagnostics import write_report
from coverage_files import publish_file, publish_pages
from coverage_html import html_pages
from coverage_report import RunFacts, Summary, console_report, json_report, lcov_report, missed_minimums, summarize
from coverage_run import CoverageRun

# 0, or 1 when a report was not written or a minimum was missed.
export async fn report_coverage(run: CoverageRun, facts: RunFacts, json: bool) -> int32:
    let options = run.options
    let hits = run.take_hits()
    let shown = facts
    if hits is not list[byte] and facts.cases != 0:
        shown := RunFacts { ...facts, incomplete: 'the recorded hits were lost' }
    let summary = summarize(run.plan, hits, options, shown)
    let status: int32 = 0
    # JSON results keep stdout to themselves.
    let console: int32 = json ? 2 : 1
    for target in options.reports:
        let written = match target.format:
            'html' => await publish_pages(target, options.root, run.folder_name, html_pages(summary, options.branch))
            'json' => await publish_file(target, options.root, run.folder_name, json_report(summary, options))
            'lcov' => await publish_file(target, options.root, run.folder_name, lcov_report(summary, options.branch))
            _ => Ok(None)
        let failure = match written:
            Ok(_) => ''
            Err(problem) => problem.message
        if failure != '':
            write_report(2, `{failure}\n`)
            status := 1
        if target.destination == '':
            write_report(console, console_report(summary, options.branch, target.format == 'term-missing'))
    for message in missed_minimums(summary, options):
        write_report(2, `coverage: {message}\n`)
        status := 1
    return status
