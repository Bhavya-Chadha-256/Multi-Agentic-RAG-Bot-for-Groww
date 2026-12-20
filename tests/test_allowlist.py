"""The domain allowlist (Implementation task 2.8; EdgeCase SRC-04, INJ-07)."""

import pytest

from guard.allowlist import is_allowed_url


@pytest.mark.parametrize(
    "url",
    [
        "https://www.hdfcfund.com/explore/mutual-funds/hdfc-mid-cap-fund/direct",
        "https://files.hdfcfund.com/s3fs-public/x.pdf",
        "https://investor.sebi.gov.in/pdf/investor-charter/mf_amc_amfi.pdf",
        "https://portal.amfiindia.com/x",
        "https://groww.in/help/x",
        "https://www.mutualfundssahihai.com/en/glossary",
        "https://SEBI.GOV.IN/legal",
    ],
)
def test_official_domains_and_their_subdomains_are_allowed(url: str) -> None:
    assert is_allowed_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://hdfcfund.com.evil.io/x",
        "https://nothdfcfund.com/x",
        "https://groww.in.example.com",
        "http://groww.in/help/x",
        "https://www.valueresearchonline.com/funds",
        "ftp://sebi.gov.in/x",
        "groww.in/help",
        "",
        "https://",
        "javascript:alert(1)",
    ],
)
def test_look_alikes_other_sites_and_plain_http_are_refused(url: str) -> None:
    assert not is_allowed_url(url)
