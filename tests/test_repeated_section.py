"""The pulse's "Repeated investor questions" section and gate V8 (Implementation task 1.5;
EdgeCase GRP-01, GRP-08, WKL-05)."""

from dataclasses import replace

from pulse.evals.oracle import valid_inputs
from pulse.report.render import RepeatedLine, render_html, render_markdown, render_text
from pulse.report.validate import validate
from pulse.report.words import count_words


def check(lines: list[RepeatedLine]) -> tuple[str, list[str]]:
    inputs = valid_inputs()
    ctx = replace(inputs.context(), repeated=lines)
    markdown = render_markdown(ctx)
    report = validate(
        ctx,
        markdown,
        [stats.theme_id for stats in inputs.top],
        inputs.taxonomy,
        inputs.reviews,
        inputs.labels,
        inputs.limits,
    )
    return markdown, [issue.code for issue in report.issues]


def test_no_repeated_questions_reads_none_this_week() -> None:
    markdown, codes = check([])
    assert markdown.endswith("## Repeated investor questions\nNone this week.\n") and codes == []


def test_two_repeated_questions_render_with_counts_and_explainers() -> None:
    lines = [
        RepeatedLine("What is the exit load on HDFC Mid Cap?", 7, "Exit load basics"),
        RepeatedLine("How do I change my SIP date?", 5),
    ]
    markdown, codes = check(lines)
    assert (
        "- What is the exit load on HDFC Mid Cap? (7 times this week); explainer: Exit load basics"
        in markdown
    )
    assert "- How do I change my SIP date? (5 times this week); explainer: none yet" in markdown
    assert codes == [] and count_words(markdown) <= 250


def test_more_than_two_lines_or_a_count_under_five_fails_v8() -> None:  # GRP-01, GRP-08
    three = [RepeatedLine(f"Question {index}?", 6) for index in range(3)]
    assert "V8" in check(three)[1]
    assert check([RepeatedLine("Asked four times?", 4)])[1] == ["V8"]
    assert check([RepeatedLine("  ", 6)])[1] == ["V8"]


def test_text_and_html_carry_the_section_too() -> None:
    ctx = replace(valid_inputs().context(), repeated=[RepeatedLine("What is the lock-in for ELSS?", 6)])
    assert "What is the lock-in for ELSS? (6 times this week)" in render_text(ctx)
    assert "<h2>Repeated investor questions</h2>" in render_html(ctx)
    assert "<p>None this week.</p>" in render_html(valid_inputs().context())
