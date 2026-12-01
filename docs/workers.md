# Workers' responsibilities and flows

This document details the one function of the [Architecture](architecture.md#the-entry-points)
that no request waits on: the reminder Lambda, woken by a clock. Every other function answers a
request: the api Lambda a call to the HTTP API, and the presignup Lambda a sign-up that Cognito
holds until it returns.

## The month-end reminder

`src/handlers/reminder.py` emails each owner, once a month, the apartments that wait for a reading,
or a bill the owner declined when the app suggested it; what an owner is told is built in
`src/common/reminder.py`, the same core the api Lambda runs, so a reminder and the chat agree on
what is billed. The rules it applies (the hint length, the billing start, the vacant mark) are in
[Domain rules](domain-rules.md).

```mermaid
sequenceDiagram
    participant S as EventBridge Scheduler
    participant R as reminder Lambda
    participant D as DynamoDB
    participant E as SES
    S->>R: daily 09:00 Asia/Jerusalem, {}
    R->>R: due today? (else stop)
    R->>D: scan access for owner rows
    loop each owner's account
        R->>D: query properties, apartments, meters, readings
        R->>E: one email, when there is anything to tell
    end
    R-->>S: error naming the failed accounts, if any
```

**Trigger.** An EventBridge Scheduler schedule, `cron(0 9 * * ? *)` in the Asia/Jerusalem zone,
invokes the function every day with an empty event. A fixed cron expression cannot name "the
month's last day less N days", so the function decides for itself whether today is the day.

**Steps.**

1. **Due check.** It goes on only when today, in Asia/Jerusalem, is the month's last day less
   `reminder_days_before_month_end` of `config/app.json` (0, so the last day itself); on any other
   day it logs that the reminder is not due and stops. An event holding `{"force": true}` skips
   this check, which is how a hand-run test on a stack sends the reminder on any day.
2. **Owners.** It scans the access table for its owner rows, since the access table is keyed by
   address alone and no query lists every account; the api Lambda scans it too, to list an
   owner's delegates. Delegates get no reminder.
3. **Lines per account.** For each apartment that is not marked vacant, ordered by property and
   then name, it adds:
   - a line naming the apartment's latest reading date, when no meter of the apartment has been
     read for its hint length or longer; an apartment whose meters were never read has no line;
   - a line per live meter whose bill the owner declined on a reading's suggestion
     (`bill_declined_on` set) and whose billing start is still on or before that day, naming the
     meter and its billing start.

   The lines of the first kind come before those of the second.
4. **Email.** An account with no line gets no email. Any other gets one plain-text email,
   with right-to-left HTML beside it and no attachment, sent through SES from `SES_SENDER` to the
   owner's address, listing the lines and saying that a bill can be asked for in the chat.

**Failures and retries.** A failure for one owner, in reading their records or sending their
email, is logged with the account, and the run goes on to the next owner. Once every owner has
been tried, the run fails with an error naming each account that failed, so the failure shows in
`aws-helper.sh --errors` and in the function's log (`aws-helper.sh --logs reminder`). The
function's asynchronous invocations are never retried (`MaximumRetryAttempts: 0`): a retry would
mail again the owners already sent. A failed owner gets no reminder that month unless the
function is run by hand with `{"force": true}`, which mails every owner again.

**Limits.** The function runs with the template's defaults for every function, 256 MB and
30 seconds, which bound how many accounts one run can read. It reads only: its role allows reads
of the access, properties, apartments, meters and readings tables, and `ses:SendRawEmail`. The
SES sandbox delivers only to verified addresses, which sign-up asks SES to verify
([Sign-in](sign-in.md)).
