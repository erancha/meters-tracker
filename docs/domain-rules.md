# Domain rules

This document details the rules that the conversation engine of
[Architecture](architecture.md#the-conversation-engine) enforces: the lifecycle of meters,
readings and bills, and the arithmetic of consumption and charge, with the exact values the code
uses. The arithmetic lives in `src/common/billing.py`, which does no I/O; the lifecycles live in
the flows under `src/common/flows/`, which [The conversation engine](conversation.md) walks
through, and the month-end reminder in [Workers](workers.md).

**Contents:** [Terms](#terms) · [Values](#values) ·
[Checks before a reading is saved](#checks-before-a-reading-is-saved) ·
[Bill lifecycle](#bill-lifecycle) · [Consumption and charge](#consumption-and-charge) ·
[Bill report](#bill-report) · [Tariffs](#tariffs) · [Readings per day](#readings-per-day) ·
[Delegates](#delegates) · [Model call cost](#model-call-cost)

## Terms

- An **account** is one building owner's data: properties, apartments, meters, readings, bills
  and tariffs. Its id is the owner's lowercase Google address.
- A **property** is a building or address; an **apartment** belongs to one property and is the
  unit that is billed. Both have free-text names, matched exactly.
- A **meter** is a water or electricity meter and belongs to one apartment. A water meter is
  identified by the serial printed on it. An electricity meter is identified by the label the
  owner writes beside it, stored as its serial with each run of spaces as one underscore
  (`מרתף_מערב`), since the number printed on an electricity meter is often the model number
  rather than a unique serial number; a typed serial is stored the same way, so a label typed
  with spaces names the same meter. A meter is **live** until a replacement retires it.
- A **reading** is a meter's value on a date, saved only after the user confirms it.
- A **bill** belongs to one apartment and covers one or more of its meters. Per meter it names a
  start reading and an end reading and records the units, the price and the amount computed when
  it was saved ([ADR 0012](adr/0012-bills-per-meter-on-request.md)).
- A meter's **billing start** is the end reading of its latest bill, or its first counted reading
  while it has never been billed. Every bill of the meter starts there, so the meter's bills
  neither overlap nor leave a gap. The meter row keeps the end reading's key as `billed_to`.
- A **late** reading is one dated on or before the billing start of a meter that has a bill: the
  time it falls in is billed already, so it is kept as history that no bill counts. Before a
  meter's first bill no reading is late: an earlier-dated reading counts and becomes its billing
  start.
- An apartment's **hint** is the number of months, 1 to 24, after which a meter left unbilled is
  suggested for a bill: at the hint length or longer, the same threshold for the reading's
  suggestion, the greeting and the reminder. It is a suggestion only: a bill may cover any stretch.
- A **tariff** is a pair of VAT-inclusive prices, per kWh and per cubic meter, in force from its
  effective date.
- A **delegate** is a Google address the owner lets work in the account
  ([ADR 0002](adr/0002-google-sign-in-and-delegation.md)): it adds what an owner adds and sees
  what the owner sees, but changes only the readings it saved today
  ([ADR 0014](adr/0014-a-delegate-changes-only-its-readings-of-today.md)); managing delegates,
  a bill's cancel or update and an apartment's vacancy are the owner's.

## Values

| Value | Where | Used for |
|---|---|---|
| `default_hint_months`: 2 | `config/app.json` | The hint the new-apartment question marks |
| `reminder_days_before_month_end`: 0 | `config/app.json` | Reminder's days before month end |
| `file_url_minutes`: 10 | `config/app.json` | Lifetime of a photo's presigned URL |
| `sidebar_min_width_px`: 900 | `config/app.json` | Narrowest window with the day panel |
| `correction_recent_readings`: 12 | `config/app.json` | Latest readings a lookup gives a meter |
| `correction_dropped_photo_days`: 7 | `config/app.json` | Days of dropped photos listed |
| `reading_jump_multiple`: 5 | `config/app.json` | Daily-average multiple that questions a reading |
| `reading_jump_ceiling_per_day`: 10, 200 | `config/app.json` | Daily use questioned, per type |
| `prepaid_defaults`: 0, 0 | `config/app.json` | A new apartment's prepaid amounts; 0 is none |
| `readings_per_day_default_months`: 3 | `config/app.json` | Months a readings count covers |
| 1 to 24 | `src/common/fields.py` | Months of a hint, and of a span back from today |
| 100 | `src/common/store.py` | Most rows one correction writes |
| 4 MiB, JPEG or PNG | `src/handlers/api.py` | Largest accepted photo, after base64 decoding |
| 200 | `src/common/store.py` | Messages `GET /chat` returns |
| 09:00 daily | `scripts/template.yaml` | When the reminder Lambda wakes |
| Asia/Jerusalem | `src/common/dates.py` | The zone of every date and of "today" |

## Checks before a reading is saved

Run in this order on confirmation of a known meter's reading, each stopping at its own card:

1. **Late.** On a meter that has a bill, a reading dated on or before its billing start is saved
   at once as late, with no further check, and the reply names the end date of the bill that
   covers its date and says that cancelling that bill would include it. A reset on a late reading
   changes no bill. On a day the meter already has a reading, the late reading is not saved: that
   reading may be a bill's edge, which no card replaces, so the reply names it and the bill that
   covers it and says to correct that reading or cancel the bill.
2. **Same date.** The meter already has a reading on that date, and a meter keeps one reading a
   day. "להחליף" replaces its value and photo, "ביטול" drops the new photo, and a date typed for
   either reading moves it off that day, after which the new reading is checked again.
3. **Lower than before.** The value is below the meter's latest earlier reading. The user picks
   misread (retake or type the value), replaced (refused: a replaced meter has a new serial, so
   the new one is photographed instead), or reset (the reading is saved flagged as a reset).
4. **Higher than the next.** A reading dated before a later one has a value above it, so the
   meter would run back between them, unless the later reading is a reset. The card names the
   later reading; misread asks for the value, cancel drops the photo, and a typed value or date
   corrects it. A same-day replacement and a late reading are not checked against the next
   reading, and a correction can still put a meter's values out of order; a stretch whose values
   run back then reads as such on a correction card, never as negative use.
5. **Far above the meter's history.** The consumption per day since the meter's latest earlier
   reading is above `reading_jump_multiple` times the meter's own daily average, taken over its
   earlier readings since its last reset. A meter with fewer than two such readings, or no
   consumption between them, has no average and is judged against its type's
   `reading_jump_ceiling_per_day`, set well above what an apartment uses: a typical apartment
   draws under a cubic metre of water and under 30 kWh a day, so a reading past the ceiling is
   a mistyped or misread digit far more often than a real reading. The card names the daily
   consumption and the figure it is judged against; confirm saves it, a typed value
   corrects it. A reading saved as a reset is not judged, since its consumption since the
   previous reading is unknown.
6. **Bill suggested.** When the reading is dated the apartment's hint or longer after the meter's
   billing start, the card says since when the meter is unbilled and offers to make a bill now
   (the expected answer) or later; either way the reading is saved. Bill opens a bill of the
   apartment's meters, each to its latest reading. Later records the day on the apartment
   (`bill_declined_on`), which the month-end reminder reports until a bill is saved. The stretch
   is measured from the billing start, not from the previous reading, so frequent readings never
   keep the question away. An apartment marked vacant, or one with a bill waiting for this
   reading, is not asked.

A new meter's first reading is linked by the link flow and becomes its billing start. Any saved
reading, photographed or typed, late or counted, clears the apartment's vacant mark. After a save
that has a previous reading, the reply shows it, the next reading when there is one, the
consumption since the previous (or that the meter was reset), the consumption since the billing
start, and the charge at the tariff in force on the reading's date when one is. A reading dated
before every other one names the next reading and says there is no reading before its date.

## Bill lifecycle

- **Asking.** A typed request (`bill`) names an apartment and, optionally, the meter types (both
  when none), a start date, an end date, or a span back from today ("in the last months", the
  hint when no number is named, 1 to 24 months), which ends today unless an end date is named. A
  new request replaces a bill of the same apartment still waiting.
- **Meters.** The bill takes the apartment's live meters of the requested types and its retired
  ones that still have an unbilled stretch, each as its own line.
- **Start.** Always the meter's billing start; nothing can skip a stretch. When a named start date
  differs from it, the card adds a line saying where the bill starts and why.
- **End.** With no end date, each meter's latest reading. With one: the reading on that date;
  else, with readings on both sides of it, a card asks which of the two to end at; else the one
  side there is.
- **No newer reading.** A meter with no counted reading after its billing start has nothing to
  bill: a card asks for a newer reading, as a photo or a typed value (which becomes a reading card
  dated today). The bill waits behind the reading's card and comes back once a reading of the
  apartment is saved. Answering none leaves the meter out, named as unbilled since its billing
  start.
- **Value that runs back.** A stretch whose value falls between two consecutive counted readings
  with no reset at the later one is never billed: the meter is left out, the card naming the two
  readings and saying to correct one or mark a reset.
- **Summary card.** Per meter its start and end readings, units, price and amount; the total, or
  none while a line has no price; a line per meter left out; and a note when a tariff took effect
  inside a meter's stretch. A typed date moves the end of every included meter; a typed request
  keeps only the meter types it names ("without electricity") or moves one type's end. When every
  meter is left out, the card is replaced by a reply saying there is nothing to bill.
- **Saving.** Confirming writes the bill and moves each meter's `billed_to` to its end reading, in
  one transaction conditioned on each `billed_to` still being what the card was computed from; a
  bill saved meanwhile for one of the meters drops the card with a reply saying so. The save
  clears `bill_declined_on`, marks the bill for its report, and asks for tariffs when a line has
  no price. The reply says the bill is saved and names the amount to pay, or that it waits for
  tariffs; the card stays above it with every line.
- **Cancelling.** A typed request (`cancel_bill`) shows a card naming the apartment's latest bill:
  its dates, the day it was made, its total, and, when its report was sent, that an email will
  say it is void. Only the owner may cancel, and only a bill that is the latest for each of its
  meters. Confirming deletes it and moves each meter's `billed_to` back to the bill's start,
  or to none for a meter it billed first, conditioned on `billed_to` still being the bill's end.
  When the bill's report was sent, an email under the same subject says that bill is void; a
  failed send is said in the chat. A request for tariffs that only the cancelled bill needed is
  dropped.
- **Updating.** A typed request (`update_bill`), the owner's only, names an apartment and
  optionally meter types, all when none is named. For each type it takes the apartment's latest
  bill holding a line of that type, live or retired meter alike. Only those lines change: each
  takes the price in force on its end reading's date, so a corrected price of that tariff
  reaches it and a tariff that starts after the bill's end does not, and the apartment's current
  prepaid amount for its type.
  Units and stretches stay. The card lists each changed price, allowance and amount to pay;
  confirming saves the bills and sends each one's corrected report, naming the earlier report
  to ignore. With nothing to change, a reply says so and nothing is sent.
- **Billed readings.** While a bill stands, its start and end readings may have their value
  corrected but not be deleted, re-dated or moved to another meter, and its meters may not move
  to another apartment; each refusal names the bill and says to cancel it first
  ([Corrections](conversation.md#corrections-of-saved-records)).
- **Vacant.** The owner typing that the apartment is empty (`vacant`) marks it vacant: no
  reading card suggests a bill for it, and the greeting and the reminder leave it out, until its
  next saved reading.
- **Hint.** A new apartment's link asks every how many months the owner usually bills it, with
  buttons for one to three months and `default_hint_months` marked; a typed number answers too.
  An apartment's hint is corrected like any saved field.
- **Welcome.** The first `GET /chat` of an account with no messages adds a welcome that says to
  start with a photo of a water or electricity meter.
- **Opening count.** The first `GET /chat` of a day that has no message yet, the account's
  first included after its welcome, opens with a user message asking for the readings count of
  the last `opening_count_days` days, today included ([Readings per day](#readings-per-day)),
  and its reply, for an account that holds apartments: a header naming the number of days and
  the total, then the day lines, with no line saying a period is empty. The question is kept as
  a typed request is, so a follow-up such as "ובחודשיים האחרונים?" narrows it. The admin's reply
  covers every account, and the admin gets no greeting or report of its own.
- **Greeting.** The first `GET /chat` of a day that has no message yet adds a greeting naming
  every live meter of a non-vacant apartment whose billing start lies the apartment's hint or
  longer before today, with that date and the number of days since; with none, it adds nothing.
  It offers to ask for a bill only when one of those meters has a reading after its billing
  start; otherwise it says to photograph the meters first.
- **Reminder.** On the month's last day less `reminder_days_before_month_end`, each owner gets an
  email naming the non-vacant apartments with no reading for their hint or longer, and the meters
  whose suggested bill was declined and that are still unbilled since; only when it names such a
  meter does it end by offering to ask for a bill in the chat
  ([Workers](workers.md#the-month-end-reminder)).

## Consumption and charge

- **Units** of a meter over a bill's stretch run from its start reading to its end reading,
  counting only readings that are not late. A reading flagged as a reset ends one accumulation
  at the reading before it and starts the next at itself; the stretch's units are the sum.
  Consumption is per meter, so a replaced meter and its successor are separate lines. A reading
  holds one digit after the decimal point, as the meter shows it, and units keep that one digit.
- **Charge** is the units × the price for the meter's type, rounded to 2 decimal places. A bill
  line's price comes from the tariff with the latest effective date on or before its end
  reading's date; a reading's reply uses the reading's own date. With no tariff in force on that
  date the line has no price and no amount; no later or guessed tariff is used. A tariff that
  leaves a type unpriced counts as no tariff for that type. A stretch is never split: when a
  price was in force on its start date and a different one on its end date, the card and the
  report say so in one line. A first tariff that starts inside the stretch is no change.
- **Prepaid allowance.** An apartment may hold a monthly prepaid amount per meter type, what its
  tenant pays toward that utility each month. A bill line deducts its type's amount for its
  stretch's days: the allowance is the amount × the days from the start reading's date to the
  end reading's date × 12 / 365, rounded to 2 decimal places. The line's charge after it is
  never below zero, so an unused allowance stays with the owner and never lowers another line.
  A card shows a line's allowance only when a tariff prices the line.
- **Amount to pay.** A bill's total is the sum of its lines' amounts; its amount due is the sum
  of their charges after allowances; its amount to pay is the amount due rounded down to a
  multiple of 10, with or without prepaid amounts. The card shows the exact amount due struck
  through beside it. A line with no price leaves the bill with no total, due or amount to pay.
  A bill of one line shows only the amount to pay under it, on the card and in the report,
  since the line itself holds its amount and its charge after the allowance.
- **Fixed once saved.** A bill keeps the units, price, amount, prepaid amount and allowance it
  was saved with. Only a correction of the readings it counts or of its meter's type, a first
  price for a line that had none, or the owner's update of the bill changes them. A corrected
  line keeps the price and prepaid amount it was billed at unless its meter's type changed, when
  it takes the new type's price and the apartment's amount for that type.

## Bill report

- **When.** A bill's report is due once every line of the bill has a price. The step that makes
  it due sends it: saving the bill, saving the tariff that prices its last unpriced line, or a
  correction that changes its figures. A bill of one meter gets a report too. While a line has no
  price, the turn that marked the bill adds a line naming the prices it lacks.
- **Outcome.** The turn that sends a report adds a line naming the address it went to. A failed
  send adds a line saying so, in the owner's chat as well when a delegate caused it, marks the
  bill, and the first chat load of a later day sends the report again until it goes out. A
  message asking to resend, or saying the address is verified, sends every failed report of the
  account in that turn, whatever card is shown, which shows again after the lines. It first asks
  SES whether the owner's address is a verified identity: when it is not, the reply names the
  address and nothing is sent. With no failed report waiting, the reply says so.
- **Figures.** Each meter on the bill shows its start reading, its end reading, its units, its
  price and its amount, as the bill recorded them, and when a line has an allowance, a prepaid
  row and a charge-after-prepaid row. Below them the report states, for a bill of more than one
  line, the total and the amount after prepayment when it differs; then the exact amount struck
  through when rounding changed it, and the amount to pay.
- **Sending.** After the turn's replies the engine sends each marked report that `report.missing`
  finds due. `src/common/report.py` draws a one-page PDF with fpdf2, shaping the Hebrew with
  HarfBuzz and the DejaVu Sans font under `src/common/fonts/`; it is imported only when a report
  is drawn. `src/common/notify.py` sends it through SES as raw MIME, base64 encoded, from the
  verified `SES_SENDER`, under the fixed subject of [ADR 0004](adr/0004-fixed-email-subject.md);
  the api Lambda's SES policy allows every identity, since the SES sandbox also checks the
  recipient's address. A failed send never fails the turn, since the bill is already saved: it is
  logged and marked on the bill row (`report_failed`, with `report_ignored`, the report it
  replaces), and the send that goes out clears the mark.
- **Corrected report.** A correction or an update that changes a bill's figures (a line's units,
  price, amount or allowance, or the total or the amount to pay) sends the report again; when
  one was sent, the new one names it to ignore by the day it was sent. A change that leaves the
  figures as they were, such as renaming a billed meter, sends nothing.

## Tariffs

The tariffs flow (`src/common/flows/tariffs.py`) writes a tariff row only from its confirmed
card, which shows the electricity price per kWh, the water price per cubic meter, a VAT note and
the effective date.

- **Typed.** Typed prices (`set_tariffs`) with no card waiting show the card, effective today.
  On the card, typed prices replace the ones shown, a typed date moves the effective date, and
  a cancel drops it.
- **Statement photo.** The card shows the VAT-inclusive prices billed for the apartment's own
  meters and no other detail of the statement, since tariffs belong to the account rather than
  to one apartment. It is effective from the earliest date the statement shows its prices in
  force: the start of its billing period, else the period's end, else the day it was issued. A
  statement with no date takes the photo's date, and when that is the day it was sent the card
  says so and that an earlier date may be typed. While a request for tariffs waits, the card
  takes the request's bill end date instead when that is earlier than the statement's date.
  The row keeps the photo's key. Prices that exclude VAT are shown with no save button until
  prices are typed.
- **Carry-forward.** A price not given is the one in force on the effective date, recomputed
  when the date changes. A date before every saved tariff takes the earliest tariff's prices
  instead, and the card names that tariff's date: a tariff saved with too late a date is the
  usual reason a bill finds none in force, and this lets a typed earlier date apply it. With no
  tariff saved, or one in force that leaves the type unpriced, the type is saved unpriced (null).
  A card with no price at all says to type the prices or photograph a statement.
- **Asking.** A saved bill with a line that has no price in force is followed by a card that
  asks for tariffs, with no buttons, effective from the earliest end date of any bill line still
  unpriced; the tariffs card then names that date as a bill's end date until a typed date
  replaces it. When a saved tariff starts after that date, the request names its date and says
  an earlier date may be typed to apply it. The request never blocks other cards: it shows
  only when no other card awaits,
  and typed text reaches it only when no other card awaits and the text is prices or a date
  (moving it to the tariffs card), a cancel (dropping it) or a question; other typed requests pass
  it by. An ordinary save without a tariff only says there is no charge.
- **One at a time.** A statement photo replaces whichever tariffs card waits, the request or a
  tariffs card, so at most one tariffs card waits at a time.
- **Saving** writes the row under its effective date, replacing a row of the same date. It
  prices each bill line that had no price, which may make a bill's report due, and leaves a line
  already priced as it was billed. The reply lists each bill line and each unbilled stretch whose
  charge the row changes, per meter, with its units and its charge now. The earlier charge is
  left out: a tariff changes only the charge on units the line already names, and a correction's
  card is where figures stand beside the ones they replace.

## Readings per day

`src/common/readings_per_day.py` counts readings for a `readings_per_day` request and writes
nothing.

- **Day.** A reading counts under its own date, the day the meter was read, not the day its photo
  arrived, so a photo sent late fills the day of the visit; it counts toward its `recorded_by`
  address.
- **Period.** Named dates bound it, both included, ending today when no end is named. With no
  start named it reaches back from its end the months named, 1 to 24, or
  `readings_per_day_default_months` when the request names none. A start after the end is refused.
- **Person.** The owner and a delegate count everyone in the account; a named address,
  lowercased, must be the owner's, the asker's, a delegate's or one that recorded a reading
  there, so a removed delegate's readings still count, and any other is refused.
- **Place.** The chosen apartments' meters count, retired ones included; a place that names no
  apartment asks which, with "כל הדירות" among the buttons.
- **Reply.** Days with no readings are left out; a day's people are ordered by count, highest
  first.
- **Admin.** The admin's count covers every account that holds apartments, one section per
  account in its owner's address order, leaving out an account with no readings in the period. A
  named person must be known in some account; a place name that opens with an owner's address
  keeps that account alone.

## Delegates

The delegates flow (`src/common/flows/delegates.py`) writes or deletes a delegate's access row
only from its confirmed card. Only the owner may ask; a delegate's request gets the owner-only
reply and writes nothing.

- **Adding.** The request names an address, lowercased as sign-in looks it up; a request with no
  usable address shows a card with no buttons asking for one, and a bare typed answer fills it.
  The card shows the address and takes a typed address in its place. The address is refused, on
  the request, on an edit of the card and again on confirmation, when it is the owner's own,
  already a delegate here, or holds data or a delegate row elsewhere, in one neutral text that
  says nothing of what the other account holds. An address that has only signed in, with an
  owner row over an empty account, is accepted: its owner row becomes the delegate row.
- **Listing** names the delegates' addresses in alphabetical order and writes nothing.
- **Removing.** The request must name a current delegate. The card says the address loses
  access; confirming deletes the row, so the address's next sign-in opens an empty account of
  its own. A row that stopped naming the account while the card waited drops the card.
- **One transaction.** The row and the waiting cards of the address that joins or leaves are
  written together, under the same conditions as a corrected delegate address; a row that
  changed since the card was shown refuses the write and drops the card.
- **Greeting.** After the write, an address that joins is greeted in its own chat with the
  delegate welcome, and one that leaves with the welcome of its own empty account, so an address
  that had signed in before learns where it now works. A corrected delegate address greets both.

## Model call cost

Every call to the model, a refused one included since it is billed, costs its input tokens at the
model's input price, its output tokens at its output price, and the tokens the prompt cache served
at the cache-read price, or at the cache-write price on the call that stored them; reasoning
tokens count as output. The prices are dollars per million tokens in `PRICE_PER_MILLION` in
`src/common/model.py`:

| Model | Input | Output | Cache read | Cache write |
|---|---|---|---|---|
| `claude-opus-5-5` | 4.00 | 20.00 | 0.20 | 5.00 |
| `gpt-6.1-sol` | 2.00 | 10.00 | 0.10 | 0.00 |
| `gpt-6-astra` | 10.00 | 50.00 | 1.00 | 0.00 |

Each kind of call has fixed instructions, the same text on every call of that kind, and a request
is cached up to their end, so a call pays the full input price only for what follows them. The
Claude client asks for the cache with a marker on the instructions; the first call of a kind in
five minutes writes the entry and later ones read it. OpenAI caches a prompt of 1,024 tokens or
more on its own, charges nothing to write it, and reports the cached tokens inside the input
count, from which the client takes them.

A model missing from the table cannot be built: the api Lambda refuses every request on such an
`LLM_MODEL`, and the error names the table. A call the provider fails outright is not billed and
is not counted.
