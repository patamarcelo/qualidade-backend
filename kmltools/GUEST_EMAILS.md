# Guest checkout email operations

The guest export price, checkout, account credits, subscriptions and frontend
are unchanged. No migration is needed; private delivery state is stored in
the existing merge job's `metrics.guest_checkout_v1` object.

## Configuration

- `RESEND_EMAIL_API_KEY_KMLUNIFIER`: existing KML-only outbound API key.
- `KML_DEFAULT_FROM`: existing verified sender (default team@kmlunifier.com).
- `KML_REPLY_EMAIL`: optional support reply-to.
- `KML_SALES_NOTIFICATION_EMAIL`: administrative sales recipient (defaults to
  the existing KML delivery BCC address). An explicit blank disables it.
- `KML_PUBLIC_API_URL`: existing public API base for signed downloads.

Two independent messages are queued after a verified **live** guest payment
commits. The customer receives a private 30-day signed link to the final KML;
the operator receives sale details, not the customer's file or download link.
The provider's acceptance and ID are persisted. Mail failure does not undo
the payment or file unlock. Three attempts use the same payload and provider
idempotency key. An interrupted attempt can be resumed through admin or a
separately scheduled invocation of:

    python manage.py retry_guest_emails --limit 50

The command is opt-in; no shared project scheduler is changed. The provider's
idempotency window is finite; automatic retries stop conservatively at 23
hours. A manual retry after that may send an additional copy if an earlier
attempt was accepted but not recorded.

## Admin

- **Email**: Stripe customer email if available; does not create a user.
- **Ready email**: guest delivery status (or previous recovery controls for
  other jobs). "Sent" means accepted by Resend, not confirmed inbox delivery.
- **Sale email**: administrative notification status.
- **Download**: download requests counted by the backend, not proof of full
  transfer. New customer-email links also count requests separately; email
  clients and security scanners may request a link automatically.

For existing paid guest jobs, select **Guest: recover customer email from
Stripe (no email sent)**. This validates the already associated paid checkout
and saves the email, without sending or applying credits. Then, if needed,
explicitly select **Guest: send/retry pending customer and sale emails**.
Known legacy customer sends are preserved; **Guest: explicitly resend private
link to customer** is available if desired. Existing legacy sends do not have
a saved Resend ID and cannot be verified through the new status action.

Use **Guest: check email delivery status in Resend (no email sent)** to query
the provider's last reported event for recorded message IDs. A delivered
status is not proof of being read. The Resend API key must have permission to
retrieve email details; if it only allows sending, that check will not succeed.
