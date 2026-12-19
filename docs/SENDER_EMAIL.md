# Sender.net email

Transactional email (verification, password reset, welcome, receipts, reports,
alerts) and HQ campaigns can go through Sender.net. It is **off until switched
on**; with it off, email behaves exactly as before (SendGrid in production).

## Settings (Render → Environment)

| Variable | Meaning |
|---|---|
| `SENDER_API_TOKEN` | API token from Sender.net → Settings → API access tokens. Secret. |
| `SENDER_ENABLED` | `1` routes all Django email through Sender. Default off. |
| `SENDER_FROM_EMAIL` | Default `no-reply@emajinet.africa` (domain already authenticated). |
| `SENDER_FROM_NAME` | Default `Emajinet`. |
| `SENDER_REPLY_TO` | Reply-to for campaigns. Default `support@emajinet.africa`. |
| `SENDER_API_URL` | Default `https://api.sender.net/v2`. |
| `SENDER_TEST_EMAILS` | Comma-separated addresses allowed to receive test sends. |
| `SENDER_BULK_ENABLED` | `1` allows HQ campaigns to be sent. Default off. |
| `SENDER_MAX_CAMPAIGN_RECIPIENTS` | Ceiling per campaign. Default 2000. |
| `SENDER_TIMEOUT_SECONDS`, `SENDER_MAX_RETRIES` | Default 10 s, 2 retries. |

Keep `SENDGRID_API_KEY` set: it stays the fallback for any message Sender
refuses or that carries a file attachment (Sender only takes attachment URLs).
DNS (SPF, DKIM, DMARC) is not touched by any of this.

## Rollout

1. Set `SENDER_API_TOKEN` and `SENDER_TEST_EMAILS=<your address>`; leave `SENDER_ENABLED` off.
2. In the Render shell: `python manage.py sender_test_email --to <your address>`.
   Check it arrives in the inbox (not spam) on phone and desktop.
3. Set `SENDER_ENABLED=1`. Sign up a test account and use "Forgot password" to
   confirm verification and reset emails arrive.
4. HQ → Communications: write a draft, send yourself a test, check it.
5. Only then set `SENDER_BULK_ENABLED=1`, and send to the real audience by
   typing the recipient count to confirm.

SMS stays off (`SENDER_SMS_ENABLED = False` in settings) until Sender confirms
Malawi coverage and the Emajinet Sender ID is approved.

## Audience

HQ → Communications → New email: business type, subscription, sign-in activity,
business status (active / inactive / both) and, for an individual email, a list of
addresses. Everyone included must have said yes to Emajinet news. Previews show the
email at computer and phone width.

In bulk sends Sender only merges first names, so business name and type read
"your business"; test sends show the real values.

## If emails stop arriving

Render → Logs, search `[SALE_EMAIL] FAILED` and `fallback email backend`.
On 4 Dec 2026 both providers refused mail: Sender.net `403 account suspended`
then `401 Invalid or expired token`, and SendGrid `401 Unauthorized`.
Code cannot fix that: reactivate Sender (support) and create a new API token,
or put a valid `SENDGRID_API_KEY`. With `SENDER_ENABLED` off, SendGrid alone is used.

## Safety built in

- Token read from env only; never logged. Logs hold endpoint, status, masked address, no subject or body.
- Every send has an `Idempotency-Key`; POSTs are only retried with one, so retries cannot double-send.
- 429 honours `Retry-After` (capped at 10 s); 5xx and network errors retry twice; 4xx validation errors do not.
- A failed email never breaks the sale/signup that triggered it (existing dispatcher sends in the background, fallback provider second).
- HQ news is opt-in (`marketing_emails`, default off): the signup checkbox, the "Email preferences" page, and a signed unsubscribe link in every email. People unsubscribed on Sender are switched off here at the next send.
- Campaigns: HQ admins only; a test send is required (and reset by any edit); bulk switch must be on; approver types the exact recipient count; recipient list is recomputed at send time; size cap. Test sends go only to the admin's own address or `SENDER_TEST_EMAILS`.
