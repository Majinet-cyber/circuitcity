# Better sale emails (owner request 2026-12-18)

Owner/manager sale emails (v2.0.2 `notifications/sale_receipts.py`, `templates/notifications/emails/sale_instant.*`)
still read as a plain "big sale made" notice. Make them creative and worth opening, using only real data:

- A subject and headline that say what happened ("Chikondi just bought 2 bags of maize · MK 64,000 cash").
- Product pictures from the asset registry, the shop's identity, who sold it, how it was paid.
- Context from real records: today's total so far, rank of today vs this month, stock left after the sale,
  "best sale this week" only when true. No invented numbers; missing cost means profit not shown.
- Works in Gmail/Outlook (inline CSS, table layout, images optional, plain-text twin), light on data.
- Keep one event per checkout and address (existing tests in `tests/critical/test_owner_sale_emails.py`).
