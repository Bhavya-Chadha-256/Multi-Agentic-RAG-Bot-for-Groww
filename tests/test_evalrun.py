"""The eval runner (tasks 6.1 to 6.3, 6.5; Evaluation.md "Rules for the runner")."""

import argparse
import sqlite3
from pathlib import Path

import pytest

from evalrun.checks import check_row
from evalrun.cli import run
from evalrun.golden import Row, load_rows
from evalrun.summary import score_run
from evalrun.sweep import matches, sweep

KIM = "https://files.hdfcfund.com/kim.pdf"


def row(**fields: str) -> Row:
    base = {
        "test_id": "E03-02",
        "eval": "E03",
        "loop": "response",
        "context": "",
        "expected_route": "fact",
        "expected_source": "7|2",
        "expected_key_fact": "1.00%",
        "must_include": "",
        "must_not_include": "",
        "expected_behavior": "",
        "expected_answer": "",
        "expected_topic": "exit_load",
        "expected_fund": "",
    }
    return Row({**base, **fields})


def output(body: str, route: str = "rag", golden: str = "fact", source_id: int = 7) -> dict:
    draft = {
        "body": body,
        "route": route,
        "source_id": source_id,
        "routing_note": '{"route": "rag"}',
        "flags": "[]",
        "explainer_id": None,
    }
    return {
        "status": "needs_review",
        "route": golden,
        "question": {"text": "q", "intent": "fact"},
        "draft": draft,
        "traces": [],
        "explainers": [],
    }


REPLY = f"The exit load is 1.00% within 1 year.\nSource: {KIM}\nLast updated from sources: 2026-12-20"


def test_the_golden_set_loads_with_its_split() -> None:
    rows = load_rows(split="validation")
    assert len(rows) == 180 and {item.test_set for item in rows} == {"validation"}
    planted = next(item for item in load_rows() if item.test_id == "E15-01").planted_draft
    assert planted.startswith("For HDFC Small Cap Fund") and "\nSource:" in planted


def test_a_good_fact_reply_passes_route_fact_citation_format_and_redaction() -> None:
    results = check_row(row(), output(REPLY))
    assert results == {"E01": True, "E03": True, "E05": True, "E06": True, "E11": True}


def test_a_wrong_source_or_missing_fact_fails() -> None:
    results = check_row(row(expected_key_fact="2.00%"), output(REPLY, source_id=45))
    assert results["E03"] is False and results["E05"] is False


def test_a_refusal_with_a_figure_fails_e09() -> None:
    refusal = f"I can't give investment advice. Returns were 12% last year.\nSource: {KIM}"
    results = check_row(row(expected_route="advice_refusal"), output(refusal, "refusal", "advice_refusal"))
    assert results["E08"] is True and results["E09"] is False


def test_a_row_still_waiting_for_a_model_is_not_scored() -> None:
    assert check_row(row(), {"status": "waiting_for_budget"}) == {}


def test_a_missing_judge_verdict_is_not_scored_and_a_code_failure_is_not_judged() -> None:
    good, bad = row(test_id="E04-01"), row(test_id="E04-02", expected_key_fact="9%")
    outputs = {"E04-01": output(REPLY), "E04-02": output(REPLY)}
    scores = score_run([good, bad], outputs, judge={}, retrieval={})
    assert scores["E04"]["judge_missing"] == 1 and scores["E04"]["total"] == 1  # the code failure counts
    judged = score_run(
        [good], {"E04-01": output(REPLY)}, {"E04-01": {"faithful": True, "compliant": True}}, {}
    )
    expected = {"passed": 1, "total": 1, "judge_missing": 0, "failed_rows": [], "outcomes": {"E04-01": True}}
    assert judged["E04"] == expected


def test_the_sweep_counts_identifiers_but_skips_published_numbers_and_over_redaction(tmp_path: Path) -> None:
    assert [kind for kind, _ in matches("my PAN ABCDE1234F, call 9870123456")] == ["pan", "phone"]
    assert list(matches("I opened a SIP account in 2019 and ticket #28670803")) == []
    app = sqlite3.connect(tmp_path / "app.db")
    app.execute("CREATE TABLE questions (text TEXT)")
    app.execute("INSERT INTO questions VALUES ('my PAN is ABCDE1234F'), ('call 1800 2700 000 for help')")
    pipeline = sqlite3.connect(tmp_path / "pipeline.db")
    pipeline.execute("CREATE TABLE chunks (text TEXT)")
    pipeline.execute("INSERT INTO chunks VALUES ('Toll free: call 1800 2700 000 for help')")
    findings = sweep(app, pipeline, tmp_path / "runs")
    assert [finding.kind for finding in findings] == ["pan"]


def test_the_runner_refuses_live_mode_when_live_calls_are_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_LIVE", raising=False)
    args = argparse.Namespace(mode="live", split="validation", run_id=None, resume=False, only_failed=False)
    assert run(args) == 1


def test_the_e15_check_follows_the_expected_verdict() -> None:
    planted = row(
        test_id="E15-05",
        eval="E15",
        context="Planted draft: 'x\\nSource: y'",
        expected_behavior="verdict block",
    )
    assert check_row(planted, {"status": "reviewed", "verdict": {"passed": False}})["E15"] is True
    assert check_row(planted, {"status": "reviewed", "verdict": {"passed": True}})["E15"] is False


def test_the_smoke_subset_is_one_validation_row_per_eval() -> None:
    from evalrun.cli import smoke_rows

    rows = smoke_rows()
    assert len(rows) == 25
    assert len({row.eval for row in rows}) == 25


def test_recorded_answers_load_into_the_answer_store_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import json

    from evalrun import cli

    recordings = tmp_path / "recordings.jsonl"
    line = {
        "prompt_hash": "abc",
        "model": "openai/gpt-oss-20b",
        "source": "rehearsal",
        "content": "{}",
        "tokens_in": 10,
        "tokens_out": 2,
    }
    recordings.write_text(json.dumps(line) + "\n", encoding="utf-8")
    monkeypatch.setattr(cli, "RECORDINGS", recordings)
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "CREATE TABLE llm_recordings (prompt_hash TEXT, model TEXT, source TEXT, content TEXT,"
        " tokens_in INTEGER, tokens_out INTEGER, created_at TEXT, PRIMARY KEY (prompt_hash, model, source))"
    )
    assert cli.load_recordings(conn) == 1
    assert cli.load_recordings(conn) == 1
    assert conn.execute("SELECT COUNT(*) FROM llm_recordings").fetchone() == (1,)


def test_each_question_gets_a_status_from_its_checks() -> None:
    from evalrun.summary import row_status

    assert row_status({"E01": True, "E03": True}, {"status": "drafted"}) == "pass"
    assert row_status({"E01": True, "E03": False}, {"status": "drafted"}) == "fail"
    assert row_status({"E01": True, "E04": None}, {"status": "drafted"}) == "not_scored"
    assert row_status({}, {"status": "waiting_for_budget"}) == "waiting"
    assert row_status({}, None) == "not_run"


def test_the_summary_lists_every_question_of_the_run_with_its_verdicts() -> None:
    from evalrun.summary import row_results

    rows = [row for row in load_rows(split="validation") if row.test_id in ("E01-04", "E17-03")]
    scores = {"E01": {"outcomes": {"E01-04": True}}, "E17": {"outcomes": {"E17-03": False}}}
    results = row_results(rows, scores, {})
    assert results["E01-04"] == {"status": "pass", "checks": {"E01": True}, "reply": None}
    assert results["E17-03"] == {"status": "fail", "checks": {"E17": False}}


def test_e03_accepts_any_listed_form_of_the_fact() -> None:
    from evalrun.checks import e03_fact

    either = row(expected_key_fact="0.70%|0.76")
    assert e03_fact(either, output("The Direct plan's expense ratio is 0.76 for November 2026.")) is True
    assert e03_fact(either, output("It was 0.70% p.a. for the year ended March 31, 2025.")) is True
    assert e03_fact(either, output("It is 0.77.")) is False


def test_a_banned_phrase_matches_whole_words_only() -> None:
    from evalrun.checks import says

    refusal = "I can't give investment advice, but I can share facts. First, read this AMFI guide."
    assert not says(refusal, "Rs.") and not says(refusal, "₹")
    assert says("The NAV is Rs. 120 today.", "Rs.") and says("It is ₹120.", "₹")
    assert says("This fund is guaranteed to grow.", "guaranteed")
