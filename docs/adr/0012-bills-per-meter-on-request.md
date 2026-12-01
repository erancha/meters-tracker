# 0012. Bills per meter, on request, in place of billing periods

- Status: Accepted
- Date: 2026-11-30

## Context

ADR 0003 billed each apartment by periods: rows of a whole number of months, shared by the
apartment's meters, that closed on a reading at or after the end and rolled on by themselves.
That shape could not bill a long or short stretch, nor one meter alone, and a stale reading in
the middle of a period could become a meter's closing reading without the owner noticing. The
app had no users yet, so its data could be replaced rather than migrated.

## Decision

- A bill is a row of its own under the apartment. Per included meter it names a start reading
  and an end reading by key, with the units, price and amount computed when it was saved.
- A meter's billing start is the end reading of its latest bill, or its first counted reading
  while it has never been billed. Every bill of a meter starts there, so no stretch falls
  between two bills and none is counted by two. Each meter row carries `billed_to`, the key of
  that end reading, and a bill is saved in one transaction with each meter's `billed_to`,
  conditioned on the value the card was computed from.
- The owner asks for a bill in plain words, for both meters or one, up to any date; the end date
  picks a reading, and a date between two readings asks which.
- The app proposes but never imposes a rhythm: each apartment has a hint length in months,
  which a reading's card, the daily greeting and a month-end email use to suggest a bill.
- On a meter that has a bill, a reading dated on or before its billing start is saved as
  history no bill counts; before the first bill, an earlier reading becomes the billing start.
- Only the latest bill of each of its meters can be cancelled; that moves the meters'
  `billed_to` back.

## Consequences

- Periods, their rows, their reading flags and the close, swap and re-close flows are gone, and
  ADR 0003 is superseded.
- A bill's edge readings are fixed while the bill stands: their value may be corrected, but
  deleting, re-dating or moving one is refused until the bill is cancelled.
- A month-end reminder needs a scheduled function, the app's first work that no request waits on.
