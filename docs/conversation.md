# The conversation engine

This document details the conversation engine that
[Architecture](architecture.md#the-conversation-engine) summarizes: what each flow does with a
meter photo, a bill request, a typed edit, a correction of a saved record and a message it cannot
act on. The
checks, values and lifecycles those flows apply are in [Domain rules](domain-rules.md).

**Contents:** [A meter photo](#a-meter-photo) · [A bill](#a-bill) ·
[Typed edits on a card](#typed-edits-on-a-card) ·
[Corrections of saved records](#corrections-of-saved-records) ·
[Replies that ask back](#replies-that-ask-back)

## A meter photo

Each photo is its own turn. The model returns the meter type, every number on the meter that may be
its serial, each with whether any of its digits is uncertain, the meter's printed model, every
counter value it sees to one decimal with its position on the display (`top` and `bottom` on a
two-number electricity display, `single` on a water counter), whether any digit is unreadable (a
tenths digit that cannot be read leaves the value whole and marks it so), and the label the owner
added beside the meter as written (handwritten text first, else a sticker or text typed onto the
photo, never the maker's brand or markings), read in the direction it is written (often
sideways), or none when it cannot be read; owners write the apartment's name there, and on an
electricity meter that label is the serial the photo goes by, so a photo of one with no label is
unreadable, and its card asks for the label to be typed or photographed. The reading is dated
the day the photo was taken, which the browser reads from the photo's EXIF metadata and sends
with it, when it is no later than the day the photo was sent, and the card says "(תאריך
הצילום)"; otherwise the day the photo was sent. A retry on a later day keeps the date the first
read had. A card dated the day the photo was sent marks it so and says a photo taken on another
day takes its date typed, since an old photo sent today would otherwise be saved as today's
reading.

- **Statement.** A photo with no known meter type and no serial is read again as a previous
  statement; a statement becomes a tariffs card (see [Tariffs](domain-rules.md#tariffs)), dated
  from the earliest date it shows, else like a reading.
- **Not a meter.** Any other photo of an unknown type and an unknown serial is answered as
  "no meter found" and nothing is kept.
- **Unreadable.** A missing or unreadable serial asks for a retake. A value the model could not
  read at all asks for a retake or a typed value. A value read with an uncertain digit is
  proposed on the reading card, and on a new meter's summary, with a line naming the doubt; a
  typed value settles it. A value, read or typed, that equals the meter's own serial is no
  reading: the reply says so and the card asks for the reading. A new photo replaces an earlier
  unreadable card that had no serial or had the same serial, when it was sent after that card was
  shown: photos sent together are separate meters, never retakes of each other.
- **Retired meter.** A photo of a retired meter is refused, naming the live meter that replaced
  it, when its apartment has one of its type.
- **Two-number display.** With no saved choice, the card offers both numbers as its only
  buttons, the top one marked as the default, and pressing either saves the reading with that
  number. A display showing the same number twice gets a one-number card with confirm, and its
  reading leaves the choice unsaved. The position of the first saved reading chosen from two
  numbers becomes the meter's display choice, and later photos propose that position's number
  directly.
- **Several serials.** A water meter can carry more than one number (one printed on its dial,
  one engraved on its ring), so the model lists them all and the app picks: the one a meter of
  the account holds, else the only one whose length the account's live meters of the same model
  share. When more than one is left, such as on the first meter of a model, a card asks "איזה
  מספר הוא המספר הסידורי?" with a button per number, likeliest first as its default: the numbers
  the model is sure of, then in its order, nearest the counter first. A typed serial answers it
  too, and linking a meter gives each waiting question another pick by the new meter's length.
- **Reading again.** A language model picks its answer with some randomness that no setting
  removes, so it can read one photo differently from one call to the next, and a digit it adds or
  drops shows in the serial's length. So when a water photo lists numbers and none has a length
  the account's live meters of the same model share, the app reads the photo again without
  asking, three reads at most. The first read listing a number of such a length stands, else the
  last one, and the rules above and below apply to it. Each discarded read is logged as
  `meter_reread`.
- **Near-miss serial.** A read water serial that names no meter but differs in one digit from
  the serial of exactly one live water meter of the same length asks "האם זה מונה מים …?", since a
  misread digit is the model's usual serial error and a serial a digit away can as well be another
  meter. Choosing the known meter reads the photo as its reading, and the saved reading counts
  the photo as misread, as a typed serial correction does; choosing a new meter goes on to link
  the serial read, and a typed serial answers as on any card. Only the model's read is compared,
  never a typed serial, and never an electricity label: labels a character apart name different
  apartments.
- **Unknown serial.** A link flow (`src/common/flows/link_meter.py`) asks for the property and then
  the apartment, existing or new by name. A serial is named as uncertain on the property question
  when the model was unsure of a digit, or when the account has live meters of the model the photo
  names (such as "ARAD M20", compared ignoring case, spaces and punctuation) and none has the
  serial's length, since one meter model's serials share a length. A typed serial settles the doubt.
  An answer naming both ("לאונר 18, דירה קדמית") skips the apartment question; a property or
  apartment name typed on a later question corrects the one given, and the flow resumes from the
  corrected name. A new apartment also asks every how many months the owner usually bills it, its
  hint ([Bill lifecycle](domain-rules.md#bill-lifecycle)): buttons for one to three months with
  `default_hint_months` marked, or a typed number. The questions offer the existing names as
  buttons, leaving out an apartment that already has a live meter of the photo's type, since
  choosing it replaces that meter and is done by typing its name; the apartment question also offers
  the handwritten label as a new apartment's name, highlighted, unless it already names one of the
  property's apartments. A typed name that is not an existing one but is a prefix of one, or within
  two single-letter edits of one, asks whether that name was meant; a name chosen as new, by that
  question or by the label's button, is not asked about. The final card shows everything that will
  be created; on confirmation the property and apartment are created as needed, the meter is saved,
  and its reading becomes the meter's billing start. A live meter of the same type in that apartment
  is retired, dated the new reading's date; it keeps its own readings and its billing start, so its
  last unbilled stretch is billed with the apartment's next bill, as a line beside its successor's.
  When another photo of the same serial was linked while this one waited, it shows next as an
  ordinary reading card for that meter.
- **Known serial.** The card proposes the reading; the user confirms, picks the other number,
  or types a corrected value, a date, or a cancel. Cards carry no reject button: corrections and
  cancels are typed. On confirmation the checks of
  [Checks before a reading is saved](domain-rules.md#checks-before-a-reading-is-saved) run, the
  last of which may suggest a bill. A typed yes on the suggestion makes the bill, and on a "did
  you mean" card takes the match; on any other card with no confirm button it answers nothing.
- **Corrected serial.** A typed serial, whole or as a few corrected digits, replaces the one the
  model read on any card of the photo. The photo then goes to that serial's meter: a reading
  card for a known meter, the link questions for a new one.
- **Failed photos.** A photo counts as failed when its card was unreadable or stalled and a later
  photo replaced it, or when it is the saved photo and the confirmed value is not among the readable
  values the model returned for it or its serial was corrected. Choosing the other number of a
  two-number display is not a failure. A failed card with a serial hands its photos to the next
  photo of that serial. A failed card with no serial (unreadable, or stalled before the model
  answered) cannot name its meter, so it hands them to the next photo whatever its meter; the check
  that scores another model on a reading's failed photos ([Tests](development.md#backend-tests))
  may then mark such a photo "serial NO" for every model. The reading row keeps the failed photos'
  keys, in the order they were sent, and the `LLM_MODEL` value of the model that failed on them. A
  replacing duplicate reading whose new photo was read right removes the keys and the model from
  the replaced row.

## A bill

The bill flow (`src/common/flows/bill.py`) turns a typed request, or the bill option of a reading's
suggestion, into one summary card, and writes nothing before that card is confirmed. The rules it
applies, from where each meter starts to what a save writes, are in
[Bill lifecycle](domain-rules.md#bill-lifecycle). Its cards, each for the first meter that needs
one, then the summary:

- **End between two readings.** A requested end date with a reading on each side of it asks which
  to end at, with a button for each date.
- **No newer reading.** A meter with nothing after its billing start asks for a newer reading, with
  one button, none, which leaves the meter out. A photo sent meanwhile, or a typed value, shows its
  own reading card first; the bill card is set aside and comes back once a reading of the
  apartment is saved, at the step the records then lead to.
- **Summary.** Each meter's figures, the total and the meters left out, with confirm. A typed date
  moves every included meter's end; a typed bill request on the card keeps only the meter types it
  names ("בלי חשמל") or moves one type's end ("מים עד 1/11"). A cancel drops the card.
- **Cancel the latest bill.** A typed `cancel_bill` names an apartment; the card shows that
  apartment's latest bill and offers confirm.
- **List the readings.** A typed `list_readings` names a place and meter types, either optional;
  the model resolves the place with `find_records` to its recorded name: an apartment,
  "property / apartment", or a property for all its apartments. The reply, rendered by
  `src/common/listing.py`, lists each apartment's meters and their readings newest first. With a
  card waiting, the list is answered all the same and the card shows again after it, as it does
  for a typed `list_delegates`.
- **Count the readings per day.** A typed `readings_per_day` names a period, a person's address
  and a place, each optional, the place resolved as for `list_readings`. The reply, rendered by
  `src/common/readings_per_day.py`, counts each day's readings by person; it is answered with a
  card waiting, as the readings list is.
- **The admin.** The engine sends the admin's text to its own path: an answer to its waiting place
  question goes to that card, a `readings_per_day` request is answered, replacing the question
  when it asks one of its own, and anything else gets the admin reply. A new photo is refused
  unstored and a failed one is not read again. Only the admin's place questions are shown to it
  or answered; a typed answer names the place for the count to look up in every account.
- **A follow-up.** A request (`bill`, `cancel_bill`, `update_bill`, `list_readings`,
  `readings_per_day`) keeps its classification on its message; a vacancy, which writes with no
  card, is never followed. The next typed message of the same day, with no card waiting, is
  classified with that request's text and arguments, so a message that only narrows it ("רק בדירה
  הקדמית", "ובלי מים") repeats it with the change; any other message ignores it.
- **Which apartment.** A request whose apartment name records none or several (`bill`,
  `cancel_bill`, `update_bill`, `vacant`, `list_readings`, `readings_per_day`) shows a card asking
  which, with a button per candidate place, and "כל הדירות" for the readings list and count
  (`src/common/flows/place_question.py`). The card holds the request: a tap or a typed name
  completes it, and a name that names no candidate asks again. Like the field question, it comes
  first in the queue and a newer card drops it.
- **Update the latest bill.** A typed `update_bill` names an apartment and, optionally, meter
  types; the card shows, for the latest bill of each named type, every price, allowance and
  amount to pay that the current tariffs and prepaid amounts change, and offers confirm. With
  nothing to change, a reply says so and no card shows.

A card is for the billing starts it was computed from: refreshed before every answer, it is dropped
with a reason once another bill has moved one of its meters' billing starts, and a cancel card once
its bill is gone or is no longer the latest for one of its meters. A typed `vacant` request writes
the vacant mark at once, with no card.

## Typed edits on a card

A waiting card is a form, and a typed answer to a question card is an edit of its empty field. An
edit may change any field of the card at any step, and the card the flow then arrives at is shown.

- **Unreadable card.** The value, date, serial and meter type. A bare input fills the serial
  while the serial is what is unreadable, else the value.
- **Reading card and its checks.** The value, date and serial. A bare input fills the value.
- **Link questions and summary.** The value, date, serial, meter type, property and apartment,
  plus the hint while the link creates the apartment. A bare input fills the asked field, and the
  value on the summary.
- **Bill cards.** The summary and the end question take a date, which moves the end of every
  included meter; the newer-reading question takes a value, which becomes that meter's reading
  card. A bare input fills the date, or the value on the newer-reading question.
- **Tariffs card.** Both prices and the effective date. A bare number fills nothing, since it
  could be either price.
- **Current records.** A waiting card is built again from the saved records each time it is about
  to be shown, after any turn and on each load of the chat, so a correction by anyone shows on it
  at once. A card that now reads differently is shown anew; one whose records are gone is dropped,
  saying why and what to do next, and the card after it is built again in turn. An answer to a
  card that changed since it was shown is not acted on: the card is shown again.
- **Looking records up.** The classifier gets no saved records with a typed message; it looks up
  the ones the message names with `find_records`, by apartment, meter type and date. An apartment
  matches when every word of the query is a word of its property and apartment names, ignoring
  quotes, geresh and case, with a slash, hyphen or punctuation mark splitting words as a space
  does; a property matches on its own name too. A match brings its property, its meters of the
  named type with their latest `correction_recent_readings` readings and every reading of the
  named date; no name brings every property, apartment and meter without readings; every answer
  carries the reading saved last, which an undo names; tariffs and delegates come when asked. A
  name that matches nothing answers with every apartment's name, so the model can look again. A
  record from any day can be corrected from today's chat.
- **A card behind the first.** The classifier gets every waiting card with its fields, so an edit
  may name a card further back in the queue. That card takes the edit and is shown; the first card
  stays in front.
- **The record a card asks about.** A card that asks about a saved reading (the same-day,
  lower-reading and jump cards) gives the classifier that reading's id with its text and on its
  line among the waiting cards, so "the previous reading" or "the existing one" in a message
  corrects that reading with no lookup.
- **A dropped photo.** The classifier also gets the photos the app did not keep (cancelled, not a
  meter, a retired serial, or read as a statement) that the user sent in the last
  `correction_dropped_photo_days` days, today included, since an older one is rarely the photo a
  message means. Only a photo of this account that no saved reading (its own or a failed photo),
  tariff or waiting meter card holds is listed, so a photo is never counted twice; an edit naming
  any other is refused with what to do instead. A waiting statement card leaves the queue when
  its photo is reopened as a meter's. An edit naming a listed one reads the stored photo again,
  dated the day it was sent, applies its typed value, date, serial or meter type, and routes it as
  a new photo. A typed kind forces the reading: a statement becomes a tariffs card; a meter is
  never dropped as no meter, so a type the model cannot tell is asked for. A photo the model read
  no meter type in counts once among the failed photos of the reading it becomes.
- **Checks run again.** A value, date or serial changed on a check card
  ([Checks before a reading is saved](domain-rules.md#checks-before-a-reading-is-saved)) returns
  to the reading card, so the checks run again on confirmation, and takes back a reset chosen on
  the earlier reading.
- **Refused edits.** One message may change several fields. Every change is checked first, so an
  edit the card cannot take changes nothing and the card is shown again. A missing or unfitting
  value is answered with the field's question naming its current value, and the card then holds
  that field as asked: the next bare input fills it, not the default field, until the card is shown
  anew or moves to another step. Any other edit the card cannot take is answered with what the
  card takes (its buttons, a typed correction of any detail on it, or a cancel).
- **Edits that change nothing.** An edit that sets each field to the value it already holds,
  such as naming the apartment the card already names, says so and shows the card again as it
  was; the questions already answered stay answered.

## Corrections of saved records

A known meter's type and place are saved records, so no card edits them. A change to any saved
record (a property, an apartment or its hint, a meter, a reading, a tariff or a delegate's
address) is planned on a copy of the account and shown on one correction card, ahead of any
waiting card. The card lists each changed field as its new value in place of the old one, every
record the change removes, and every meter's figures (units and charge) that differ: each line
of each bill, and each meter's unbilled stretch. Nothing is written until the card is confirmed,
and then every row is written in one transaction; a correction touching more rows than that holds
is refused. Confirming plans again from the current records: when the card would say something
else it is shown again and nothing is written. A correction that changes a bill's figures sends
its corrected report ([Bill report](domain-rules.md#bill-report)). A new correction replaces one
still waiting, so only the latest can be confirmed; a message giving another value for what the
card shows ("לא, 845") is such a new correction.

A bill names its start and end readings by key and meter, so while it stands those readings and
its meters keep both. Every refusal that protects a bill names it, by apartment and dates, and
says to cancel it first.

- **Warn or refuse.** A value out of order with its neighbours is a warning on the card, since
  fixing two wrong readings passes through that state, and so is a reading the change makes late,
  named with the end of the bill that covers its date. A refusal shows no confirmation and names
  the reason and what to do instead: two readings of a meter on one day, two live meters of one
  type in an apartment, two tariffs of one date, a repeated name in one property or account, a
  billed meter deleted (by name or with its apartment or property), merged into another or moved
  to another apartment, a bill's start or end
  reading gone, and a bill line whose value would run back with no reset, named by the two
  readings where it falls.
- **A reading's value or reset.** In a billed stretch, its start and end readings included, the
  bill's line is recomputed at the price it was billed at; in the unbilled stretch, the meter's
  figures since its billing start are. A late reading counts in neither.
- **A reading's date.** A bill's start or end reading cannot be re-dated. A reading counted inside a
  bill's stretch may be re-dated within that stretch, and the bill recomputes; re-dated out of it, a
  reading that carries a reset is refused, and any other becomes late when its meter has a bill and
  the new date is on or before the billing start, and counts again when it is after. On a meter
  never billed, no date makes a reading late.
- **A reading on another meter.** A bill's start or end reading cannot move, and neither can a
  reset a bill counts. Any other reading moves, late on the target meter when that meter has a
  bill and the reading is dated on or before its billing start; moving a meter's last reading
  follows the rule of deleting it.
- **Delete a reading.** A bill's start or end reading cannot be deleted. A counted reset passes to
  the meter's next reading, whose count would otherwise run back across it; a late reading's reset
  passes nowhere.
- **A meter's last reading.** Deleting it deletes the meter too, which undoes its link. A
  replacement the link caused is undone, so the replaced meter is live again. An apartment or
  property left empty goes too. The card lists each.
- **A meter's serial.** The meter keeps every former serial, so a card holding an old serial still
  finds its meter, and its bill lines follow the new serial; a renamed meter's bill sends no new
  report, since its figures are unchanged. A serial another meter holds merges the two: allowed
  for the same type and apartment, the readings join (late by the kept meter's billing start) and
  the other row goes; another type or apartment, a same-day clash, or a merge that takes a billed
  meter away is refused.
- **A meter's apartment.** A meter never billed moves; a billed one is refused, so a meter's bills
  stay under the apartment a cancel reads them from.
- **A meter's display.** It changes which number later photos read; the card lists the meter's
  past readings, each correctable by its value. A water meter, with one number, has no display.
- **A meter's retirement.** A date retires the meter by hand; a blank brings a retired meter back.
- **Merge.** Apartments merge by moving every meter of the one that goes, then deleting it.
  Properties merge by moving every apartment of the one that goes, then deleting it.
- **Delete a property or apartment.** An apartment goes with its meters and their readings, and
  a property with its apartments. The card lists each apartment and each meter, a meter with the
  number of readings that go with it, and a property left with no apartment by the last meter's
  removal; an apartment that held no meter goes alone and its property stays. A billed meter
  among them refuses the whole delete, naming its bill. A bill has no delete: it is cancelled
  ([Bill lifecycle](domain-rules.md#bill-lifecycle)).
- **An apartment's hint.** A number of months, 1 to 24; it changes when the app suggests a bill,
  and no figure.
- **A tariff.** Its prices, its date and its deletion recompute the charge of every unbilled
  stretch they reach, and price a bill line that had no price; a priced bill line keeps the price
  it was billed at.
- **A delegate's address.** Owner only. The card says which address loses access and which gains
  it, and that the new address loses a waiting card it holds. An address that holds data or
  delegates for another owner is refused, on the card and again on confirmation, in one neutral
  text. Confirming clears the waiting items of both addresses in the same transaction.
- **A delegate's corrections.** A delegate may change or delete only a reading it saved today,
  the one record that carries who added it and when; a message touching any other record gets
  the owner-only reply, with no card. Deleting such a reading takes along the place a link made
  for it, so a delegate undoes a link made today.
- **Failed photos.** A saved reading whose value or serial changes adds its photo and the model's
  name to its failed photos, once.
- **Day panel.** The acting person's photos have their reading tags brought in step with the
  records: a photo whose reading is gone counts as dropped. Other people's tags are left as they
  were.

## Replies that ask back

No reply only says it did not understand. Each comes from a fixed template in
`src/common/texts.py`, chosen by `ask_back` (`src/common/flows/`) from the intent and the field
table; the model never writes it.

- **A missing or unfitting value** on a saved record or a dropped photo shows a question card
  naming the field's current value, with the field's how-to text. It comes first in the queue,
  ahead of a correction, and its answer fills only that field: a bare value never reaches a card
  behind it. The completed message then goes on as it would have, so a value that still does not
  fit asks again. A cancel drops the question; a new one replaces it, and so does the first card of
  any newer photo, correction or request, so text meant for that card never fills the question.
- **A how-to question** about a field gets that field's how-to text and an offer to make the change
  here; one about no field gets what the assistant can do.
- **A message fitting several records** lists them, so the next message can name one.
- **A bare value with no card waiting** asks what it is, and nothing is written.
- **A request the app does not offer**, such as a reminder on a date, says so, then what it can do.
- **Anything else** gets what the assistant can do, with an example naming one of the account's own
  apartments; an account with no apartment is told to start with a photo. On a card, it gets what
  that card takes, and the card again. A record the account lacks, an unknown field on a record,
  and an unknown field on a dropped photo each name what can be done instead.
- **A dropped card.** A card whose records a correction removed is dropped as soon as it would
  show, with the reason and the next step.
