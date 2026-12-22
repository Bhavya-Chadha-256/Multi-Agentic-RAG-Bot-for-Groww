"""Each question shows the path the router picked, in plain words (Question queue)."""

from agents.queue import path_of


def test_every_route_has_a_plain_label() -> None:
    assert path_of("handover", {})[0] == "Handed to you: account"
    assert path_of("refusal", {})[0] == "Refused: advice"
    assert path_of("rag", {})[0] == "Answered from documents"
    assert path_of("fallback", {"out_of_scope": True})[0] == "Out of scope"
    assert path_of("fallback", {})[0] == "Not in the documents"
    assert path_of(None, None, "waiting_for_budget")[0] == "Waiting for AI quota"
