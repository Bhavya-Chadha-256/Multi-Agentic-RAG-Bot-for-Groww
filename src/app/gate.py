"""The shared-password gate shown on first load (EdgeCase UI-01)."""

from __future__ import annotations

import hmac
import time

import streamlit

FAILURE_DELAY_SECONDS = 1.0


def password_matches(entered: str, expected: str) -> bool:
    return hmac.compare_digest(entered.encode("utf-8"), expected.encode("utf-8"))


def signed_in(expected: str | None) -> bool:
    """Return True once the visitor has entered the password. Shows the form until then."""
    if streamlit.session_state.get("signed_in"):
        return True
    streamlit.title("Groww support and product pulse")
    if not expected:
        streamlit.error("APP_PASSWORD is not set, so nobody can sign in. Add it to the app's secrets.")
        return False
    with streamlit.form("sign_in"):
        entered = streamlit.text_input("Password", type="password")
        submitted = streamlit.form_submit_button("Sign in")
    if submitted and password_matches(entered, expected):
        streamlit.session_state["signed_in"] = True
        streamlit.rerun()
    if submitted:
        time.sleep(FAILURE_DELAY_SECONDS)
        streamlit.error("That password is not right.")
    return False
