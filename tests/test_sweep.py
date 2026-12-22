"""The personal-data sweep: what it counts and the one join it skips (task 6.3)."""


def test_a_year_then_a_count_on_the_next_line_is_not_an_account_number() -> None:
    from evalrun.sweep import year_then_number

    assert year_then_number("2026\n10518")
    assert not year_then_number("3456\n7890\n1234")  # an Aadhaar split across lines still counts
    assert not year_then_number("501234567890")
