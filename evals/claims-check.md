# Day 1 grounding check: the 15 claims, beside their sources

The 15 claims are drawn with a fixed seed from the day 1 live outputs (`evals/report.md`, "Grounding sample").
Code checked each claim against its source and found every figure there. Each row below puts the closest
sentence from the source next to the claim, so the check is one comparison per row.

Signed off by the project owner on 2026-12-22: all 15 yes. The sign-off is the owner's: the course's third required check is a person verifying the 15 claims. Read each row,
open the link if you want to see the page, and reply "1 yes, 2 yes, ..." (or "all 15 yes"). Claude records
your verdicts in the report and the results record.

| # | Claim | What the source says | Source | Your verdict |
|---|---|---|---|---|
| 1 | The redemption amount will reflect in your bank account within 3-4 working days. | Tap 'Confirm Withdrawal.' The amount will reflect in your bank account within 3-4 working days. | https://groww.in/help/mutual-funds/order/how-to-withdraw-redeem-4 | yes |
| 2 | The benchmark of the HDFC Mid Cap Fund is the NIFTY MIDCAP 150(TRI). | Factsheet, HDFC Mid Cap Fund page: "#Benchmark Name: NIFTY MIDCAP 150(TRI)" | https://www.hdfcfund.com/mutual-funds/factsheets | yes |
| 3 | Navigate to the Mutual Funds section on your home screen, select the SIPs tab at the top, and choose the SIP you wish to modify. | Navigate to the 'Mutual Funds' section on your home screen. | https://groww.in/help/mutual-funds/mf-sip/how-to-change-sip-date-or-amount | yes |
| 4 | An exit load of 1.00% is payable if units are redeemed or switched out within 1 year from the date of allotment. | In respect of each purchase / switch-in of Units, an Exit Load of 1.00% is payable if Units are redeemed / switched out within 1 year from the date of allotment. | https://www.hdfcfund.com/explore/mutual-funds/hdfc-small-cap-fund/direct | yes |
| 5 | The exit load on the HDFC Mid Cap Fund is 1.00% if units are redeemed or switched out within 1 year from the date of allotment. | ● In respect of each purchase/switch-in of Units, an Exit Load of 1.00% is payable if Units are redeemed/switched-out within 1 year from the date of allotment.● No Exit Load is payable if Units are redeemed/switched-out after 1 year from the date of allotment. | https://www.hdfcfund.com/explore/mutual-funds/hdfc-mid-cap-fund/direct | yes |
| 6 | No exit load is payable if units are redeemed or switched out after 1 year from the date of allotment. | ● In respect of each purchase/switch-in of Units, an Exit Load of 1.00% is payable if Units are redeemed/switched-out within 1 year from the date of allotment.● No Exit Load is payable if Units are redeemed/switched-out after 1 year from the date of allotment. | https://www.hdfcfund.com/explore/mutual-funds/hdfc-mid-cap-fund/direct | yes |
| 7 | The minimum investment required for the HDFC ELSS Tax Saver scheme is ₹500. | "SIP as well as Lump Sum investments are permitted with the minimum application amount being ₹500." | https://www.hdfcfund.com/explore/mutual-funds/hdfc-elss-tax-saver-fund/direct | yes |
| 8 | No exit load is payable if units are redeemed or switched out after 1 year from the date of allotment. | No Exit Load is payable if Units are redeemed / switched out after 1 year from the date of allotment. | https://www.hdfcfund.com/explore/mutual-funds/hdfc-small-cap-fund/direct | yes |
| 9 | Tap 'Change Amount/Date', update the amount as needed, then click 'Save Changes', review your changes and click 'Confirm'. | Update the amount or date as needed, then click 'Save Changes'. | https://groww.in/help/mutual-funds/mf-sip/how-to-change-sip-date-or-amount | yes |
| 10 | The inception date of the HDFC Small Cap Fund is April 03, 2008. | Factsheet, HDFC Small Cap Fund page: "Date Of Inception / Allotment: April 03, 2008" (true for the fund; the question asked about the direct plan, which is why that reply failed its fact check) | https://www.hdfcfund.com/mutual-funds/factsheets | yes |
| 11 | Incomplete Aadhaar verification. | Incomplete Aadhaar verification | https://groww.in/help/my-account/ma-kyc/why-do-i-need-to-reverify-my-kyc--63 | yes |
| 12 | Quote: "Raised a ticket about my KYC four days ago and still no reply from support. Using the app for 2 years." | Review text in the fixture week: "Raised a ticket about my KYC four days ago and still no reply from support. Using the app for 2 years." | `evals/golden/weeks/week_03.jsonl` | yes |
| 13 | Unverified contact details. | Unverified contact details | https://groww.in/help/my-account/ma-kyc/why-do-i-need-to-reverify-my-kyc--63 | yes |
| 14 | Click on 'Verify Now' in the message board. | Click on 'Verify Now' in the message board. | https://groww.in/help/my-account/ma-kyc/why-do-i-need-to-reverify-my-kyc--63 | yes |
| 15 | Quote: "Support was okay, the problem is my SIP installment keeps failing every month." | Review text in the fixture week: "Support was okay, the problem is my SIP installment keeps failing every month." | `evals/golden/weeks/week_03.jsonl` | yes |

Sources for claims 12 and 15 are the review texts of fixture week 3, in `evals/golden/weeks/week_03.jsonl`.
