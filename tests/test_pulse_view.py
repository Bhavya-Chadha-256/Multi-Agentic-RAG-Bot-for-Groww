"""The pulse view the Weekly pulse screen can reuse (kept from the retired FastAPI dashboard tests)."""

from pathlib import Path

from test_pipeline_deliver import deliver, pulse_llm
from test_pipeline_pulse import seed

from pulse.config import Settings
from pulse.models import RunStatus
from pulse.report.words import count_words
from pulse.store import Store
from pulse.timeutil import window_for_week
from pulse.web.pulse_view import pulse_view

WEEK = "2026-W42"


def test_pulse_view_matches_rendered_markdown(tmp_settings: Settings, tmp_store: Store) -> None:
    seed(tmp_store)
    out = deliver(tmp_settings, tmp_store, pulse_llm(), None, until_stage="validate")
    view = pulse_view(Store.open_readonly(Path(tmp_settings.paths.db)), tmp_settings, WEEK)
    markdown = (out.run_dir / "pulse.md").read_text()
    assert view is not None and view["status"] == "VALIDATED" and view["markdown"] == markdown
    assert view["title"] in markdown and view["meta_line"] in markdown and len(view["themes"]) == 3
    for theme in view["themes"]:
        assert (
            theme["name"] in markdown
            and f"{theme['share_pct']}%" in markdown
            and theme["summary"] in markdown
        )
    assert all(quote["text"] in markdown and quote["theme_id"] for quote in view["quotes"])
    assert view["max_words"] == tmp_settings.pulse.max_words
    assert all(action["text"] in markdown for action in view["actions"])
    assert view["word_count"] == count_words(markdown)
    assert view["checks"] == {f"V{number}": True for number in range(1, 8)}


def test_pulse_view_prefers_the_latest_run_with_a_pulse(tmp_settings: Settings, tmp_store: Store) -> None:
    seed(tmp_store)
    deliver(tmp_settings, tmp_store, pulse_llm(), None, until_stage="validate")
    later = window_for_week("2026-W42", tmp_settings.window.weeks, tmp_settings.window.timezone)
    tmp_store.create_run("2026-W42-20261022T090923", later)  # a backfill run that stopped early
    tmp_store.set_run_status("2026-W42-20261022T090923", RunStatus.FAILED)
    view = pulse_view(Store.open_readonly(Path(tmp_settings.paths.db)), tmp_settings, "2026-W42")
    assert view is not None and view["status"] == "VALIDATED" and view["has_pulse"]
    assert view["latest_status"] == "FAILED"
