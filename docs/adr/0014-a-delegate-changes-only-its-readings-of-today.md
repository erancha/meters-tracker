# 0014. A delegate changes only its readings of today

- Status: Accepted
- Date: 2026-12-04

## Context

ADR 0002 let a delegate do everything an owner does except managing delegates. Corrections then
refused a delegate a few wide deletes (an apartment, a property, a meter with its history), but
a delegate could still edit any record, delete any reading or tariff, cancel or update a bill and
mark an apartment vacant. The operator wants a delegate to be an extension of the owner who
takes no destructive action: it may change only what it added today. Of the stored records only
a reading carries who added it (`recorded_by`) and when (its `seq` starts with the save day).

## Decision

A delegate's correction passes only when every operation targets a reading whose `recorded_by`
is the delegate and whose `seq` falls on today; any other operation refuses the whole message
with the owner-only reply, before a card is shown. Cancelling a bill, updating a bill and marking
an apartment vacant are the owner's too. Adding stays open to a delegate: photos and the answers
that save them, links, tariffs and bills. Records are not stamped with who added them, so a
meter or apartment a delegate created is the owner's to change, except through deleting its one
reading of today, which takes along the place its link made.

## Consequences

- One check in `corrections.plan` replaces the delegate's separate refusals.
- A delegate sees what the owner sees, every person's readings included.
- A delegate's mistake older than today, or on any record but its reading, waits for the owner.
- The owner's powers do not change.
