"""Code rules applied to the orchestrator's answer (EdgeCase RTE-04)."""


def test_rte_04_another_fund_house_without_hdfc_is_out_of_scope() -> None:
    from agents.orchestrator import Asked, apply_code
    from agents.schemas import OrchestratorOut
    from agents.settings import load_agent_settings
    from guard.hints import code_hints

    settings = load_agent_settings()
    model = OrchestratorOut(intent="fact", topic="exit_load", fund="hdfc_small_cap", confidence=0.9,
                            rephrased_question="What is the exit load of SBI Small Cap Fund?")  # fmt: skip
    asked = Asked("What is the exit load of SBI Small Cap Fund?", code_hints("SBI Small Cap", settings.hints))
    found = apply_code(model, asked, settings.low_confidence)
    assert found.intent == "out_of_scope" and found.fund == "none"
    bank = "Can I set up AutoPay for my HDFC Mid Cap SIP from my SBI account?"
    assert (
        apply_code(model, Asked(bank, code_hints(bank, settings.hints)), settings.low_confidence).intent
        == "fact"
    )
    plain_bank = "Can I pay my SIP from an SBI account?"
    hints = code_hints(plain_bank, settings.hints)
    assert (
        apply_code(model, Asked(plain_bank, hints), settings.low_confidence).intent == "fact"
    )  # no fund named


def test_how_to_change_a_sip_amount_carries_the_sip_topic_hint() -> None:
    from agents.settings import load_agent_settings
    from guard.hints import code_hints

    hints = code_hints("How do I change my SIP amount on Groww?", load_agent_settings().hints)
    assert "sip_changes" in hints.topics and hints.advice is None
