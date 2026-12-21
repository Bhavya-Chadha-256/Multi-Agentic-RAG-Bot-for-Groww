"""An MCP token added to the secrets after the app started is picked up on the next page load.

The runtime is cached by Streamlit, so a gateway decided once at start-up would stay missing until a reboot.
"""

import pytest

from app import main


def test_a_token_added_later_creates_the_gateway(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MCP_AUTH_TOKEN", raising=False)
    monkeypatch.setattr(main, "secret", lambda name: None)
    assert main.make_gateway_factory() is None
    monkeypatch.setattr(main, "secret", lambda name: "t" * 64 if name == "MCP_AUTH_TOKEN" else None)
    assert main.make_gateway_factory() is not None


def test_the_page_load_retries_a_missing_gateway() -> None:
    import inspect

    source = inspect.getsource(main.run)
    assert "runtime.gateway_factory is None" in source and "make_gateway_factory()" in source
