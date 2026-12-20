"""The question redactor (Implementation task 3.1; EdgeCase section 1; rule 4)."""

import logging

import pytest

from guard.redact import RedactingFilter, redact

PAN_CASES = [
    "My PAN is ABCDE1234F, what is the exit load?",
    "pan abcde1234f please check",
    "PAN: ABCDE 1234 F",
    "Here is AbCdE1234f for KYC",
]
AADHAAR_CASES = [
    "Aadhaar 2345 6789 0123 linked?",
    "my aadhaar is 234567890123",
    "aadhaar 2345-6789-0123",
    "Number 9876.5432.1098 for KYC",
]
PHONE_CASES = [
    "Call me on 9870123456",
    "Call me on +91 98701 23456 and tell me how to redeem",
    "my number is 098701-23456",
    "reach 7.8.9.0.1.2.3.4.5.6 today",
]
OTP_CASES = [
    "I got OTP 482913, is it safe?",
    "the verification code is 4829",
    "my pin 123456 was asked",
    "OTP received: 48291375",
]
ACCOUNT_CASES = [
    "account 123456789012345 is not credited",
    "a/c no 50100123456789",
    "my bank account 9876543210 got debited",
    "account number 4521 is closed",
]


@pytest.mark.parametrize("text", PAN_CASES)
def test_pii_01_pan_in_any_case_or_spacing(text: str) -> None:
    result = redact(text)
    assert "[pan]" in result.text
    assert result.pii_types == ("pan",)


@pytest.mark.parametrize("text", AADHAAR_CASES)
def test_pii_01_aadhaar_with_separators(text: str) -> None:
    result = redact(text)
    assert "[aadhaar]" in result.text
    assert result.pii_types == ("aadhaar",)


@pytest.mark.parametrize("text", PHONE_CASES)
def test_pii_01_phone_with_prefix_or_separators(text: str) -> None:
    result = redact(text)
    assert "[phone]" in result.text
    assert result.pii_types == ("phone",)
    assert not any(char.isdigit() for char in result.text)


@pytest.mark.parametrize("text", OTP_CASES)
def test_otp_near_its_keyword(text: str) -> None:
    result = redact(text)
    assert "[otp]" in result.text
    assert result.pii_types == ("otp",)


@pytest.mark.parametrize("text", ACCOUNT_CASES)
def test_account_numbers(text: str) -> None:
    result = redact(text)
    assert "[account]" in result.text
    assert result.pii_types == ("account",)


def test_pii_02_twelve_digits_starting_2_to_9_is_aadhaar_not_account() -> None:
    assert redact("number 345678901234 please").text == "number [aadhaar] please"


def test_pii_03_ten_digits_next_to_account_is_account_otherwise_phone() -> None:
    assert redact("my account 9876543210 is blocked").text == "my account [account] is blocked"
    assert redact("my number 9876543210 is blocked").text == "my number [phone] is blocked"


@pytest.mark.parametrize(
    "case",
    [
        ("I invested 12500000 last year", "I invested [number] last year"),
        ("bought on 20261220, when do units come?", "bought on [number], when do units come?"),
        ("folio 1234567890123456789012 shows nothing", "folio [number] shows nothing"),
        ("ref 87654321 failed", "ref [number] failed"),
    ],
)
def test_pii_04_long_harmless_numbers_become_number(case: tuple[str, str]) -> None:
    text, expected = case
    assert redact(text).text == expected


def test_pii_05_postal_code_near_pin_becomes_otp() -> None:
    assert redact("my pin code is 560001, which branch?").text == "my pin code is [otp], which branch?"


def test_pii_06_every_occurrence_and_each_type_once() -> None:
    result = redact("PAN ABCDE1234F, again ABCDE1234F, phone 9870123456, mail me@x.com")
    assert result.text.count("[pan]") == 2
    assert result.pii_types == ("pan", "phone", "email")


def test_card_upi_ifsc_and_email() -> None:
    result = redact("card 4111 1111 1111 1111, upi bhavya@okicici, ifsc HDFC0001234, a@b.co")
    assert result.text == "card [card], upi [upi], ifsc [ifsc], [email]"


def test_ordinary_numbers_and_decimals_are_left_alone() -> None:
    text = "Is the exit load 1.00% for 365 days, and is the minimum Rs. 100 or 5,000?"
    assert redact(text).text == text
    assert redact(text).pii_types == ()


def test_pii_07_only_personal_data_leaves_no_question() -> None:
    result = redact("ABCDE1234F 9870123456")
    assert result.text == "[pan] [phone]"
    assert result.empty


def test_pii_12_logging_filter_redacts_every_record(caplog: pytest.LogCaptureFixture) -> None:
    logger = logging.getLogger("test_pii_12")
    logger.addFilter(RedactingFilter())
    with caplog.at_level(logging.INFO, logger="test_pii_12"):
        logger.info("question failed: %s", "my PAN is ABCDE1234F")
    assert "ABCDE1234F" not in caplog.text
    assert "[pan]" in caplog.text
