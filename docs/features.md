# Feature overview

This document details, surface by surface, what a user of the browser app sees and does: the
product the [README](../README.md) overview lists. How the app is built is in
[Design patterns](design-patterns.md#the-browser-app-renders-the-servers-snapshot); the flow
behind each reply is in [The conversation engine](conversation.md), its reading and bill rules
in [Domain rules](domain-rules.md). Every screen is in Hebrew, right to left, and follows the
app inside the phone of the [demo](demo/demo.html).

**Contents:** [Landing page](#landing-page) · [Chat](#chat) · [Cards](#cards) ·
[Corrections](#corrections) · [Photos](#photos) · [Tariffs](#tariffs) · [Delegates](#delegates) ·
[Admin](#admin) · [Day panel](#day-panel) · [Report email](#report-email) ·
[Reminder email](#reminder-email) · [Account menu](#account-menu)

## Landing page

A signed-out visitor sees one card, laid out like the landing pages of the author's other apps:
the tab's gauge icon and the app's name, a tagline, and the build's version and commit date; a
one-line pitch and three numbered steps; a "more" toggle that adds eight details, the chat first,
condensing the README's overview, and folds them back; and the "sign in with Google" button.
Under the button, a "why sign in with Google?" toggle opens a framed panel on why it is safe,
ending with a link to Google's help page; a ✕ closes it. The end of that toggle's line holds the
link to the animated demo, so a phone's first screen shows it; it opens in a new tab, with a
tooltip giving the demo's length at the double speed it starts at and that it reads best on a
computer. On a browser's first visit the demo link flashes twice after 5 seconds, then the
sign-in button once after 9; on a later visit the button flashes once after 3 seconds, then the
demo link once after 6. The page follows the system's dark mode. Below the card, one line of
links opens WhatsApp with an invite prefilled as a received recommendation, which gives the app's
address and then the demo's, and the source repository on GitHub. A sign-in whose
final step fails, or a first sign-in by an address not on the deployment's allowed list, shows the
Hebrew reason in place of the chat; a refusal's reason names the deployment's admin address to ask
for access. Beside it, one button starts sign-in again with another Google account, and a second
copies the admin's address to the clipboard, with a note below saying it was copied. The reason
leaves the address bar once shown, so a reload lands on the landing page.

## Chat

- The thread shows the history, oldest first: the user's texts and photos on one side, the
  app's replies on the other. Every message, the user's and the app's, shows its date and time
  to the minute, in Israel time, just below its bubble on the bubble's own side. The thread
  opens at its bottom and keeps its bottom in view as it grows, so the latest reply and the
  thinking line sit just above the composer.
- A new account's thread opens with a welcome that says to start with a meter photo. A
  delegate's first visit names the owner's address, says the delegate works in that account,
  and that bill reports go to that address.
- A new day's thread, the first visit's included after its welcome, opens as if the user had
  asked "כמה קריאות נרשמו בכל יום ב־7 הימים האחרונים?": that question in the user's bubble, then
  the reply "קריאות ב־7 הימים האחרונים: 5" with a line per day with readings as in the count
  question above, over the whole account for the owner and a delegate alike. An earlier day and
  later visits of the same day show it as written.
- At the bottom, the composer holds the camera button, the draft and the send button. Send is
  disabled only while the draft is empty. A typed reply is sent even while the card awaiting
  an answer offers a confirm button; the server reads it with that card as context.
- A sent text or photo shows at once, before the server answers. A turn the server refused
  shows a notice that the message was not sent; a turn whose answer was lost on the way shows
  no notice, and the chat reloads to show whatever the server did with it.
- A text or photo that could not be handled, for any reason, shows "לא טופל" and a "ניסיון חוזר"
  button under it, which stays after a reload. A retry handles the same message, with no second
  bubble and no new photo, and the message shows the time of its latest retry beside its sent
  time. A message that never reached the server keeps the button only while the page is open.
- While a message or photo is on its way, or a photo is still being read and no card is shown,
  the end of the thread shows "חושב" with moving dots. Then the chat checks for news every five
  seconds, so the card of a photo that took long to read appears without a reload.
- The count of waiting items appears in the panel beside the chat, or in the strip under the
  header on a phone, not in the chat itself.

## Cards

- A reply that needs an answer is a card: a title, its lines, and buttons. The card's expected
  answer, confirm where it offers one, is the primary button; the other options are chips
  beside it.
- A reading card for a two-number display has only the two numbers as buttons: the marked one,
  the upper at first, is primary, and pressing either saves the reading with that number.
- Each question card highlights the answer it expects: making a bill on a reading of a meter
  unbilled past its apartment's hint, "misread" on a reading lower than the one before, and the
  usual number of months on a new apartment's hint question. A card whose options are even, such
  as which reading a bill ends at, highlights none.
- A reading far above what the meter's history makes plausible gets a card naming the daily
  consumption and the meter's usual figure before it is saved; confirm saves it, a typed value
  corrects it. A value typed that is the meter's own serial is answered as the serial, and the
  card asks for the reading.
- The new-meter questions offer each existing property and apartment as a button, in
  alphabetical order. A typed name
  that is a prefix of an existing one, or two letters or fewer from it, gets a card asking which
  was meant, with the existing name highlighted and a button for a new one by the typed name.
- A bill is asked for in a sentence ("סכם את הצריכה לדירה קדמית", "חשבון מים בלבד לדירה
  קדמית"). Its card lists each meter's start and end readings, units, price and amount, the
  total, and the meters left out with the reason; "אישור" saves it. "בלי חשמל" or a date typed on
  the card changes it first. A meter with no newer reading asks for one, and a photo sent then
  brings the bill back once its reading is saved.
- "בטל את החשבון האחרון לדירה קדמית" shows the apartment's latest bill with confirm. "הדירה
  ריקה" marks the apartment vacant at once.
- "עדכן ושלח שוב את החשבון האחרון לקדמית", or with "רק מים", shows what the current tariffs and
  prepaid amounts change in the latest bill; confirming saves it and emails the corrected report.
  "התשלום מראש לחשמל בקדמית הוא 300" changes an apartment's monthly prepaid amount, one type or
  both in one message, through the usual correction card.
- "הצג את הדירות", "הצג את כל הקריאות", or "...של עורפית בלאונר 18" or "קריאות המים של קדמית",
  or "לאילו דירות כלול מים וחשמל בשכר הדירה?", lists the apartments those words name, each with
  the monthly amounts its rent includes, when it includes any, and each meter of it with its
  readings newest first, marking the readings that start or end a bill, a reset and a late
  reading; no card, nothing changes. Several apartments are numbered by their order in the
  reply.
- "כמה קריאות נרשמו בכל יום?", or "...בחודשיים האחרונים", "...בקדמית", or "כמה קריאות רשמה
  dana@x.com?", counts the readings of each day by the person who recorded them: a line with the
  period and its total, then each day with readings, newest first: one line when one person
  read that day ("03/12/2026 — 12 קריאות (dana@x.com)"), else the day's line followed by a line
  per person ("• owner@x.com: 2"). With no period named it covers the last three months; no
  card, nothing changes. A delegate who asks sees everyone in the account, as the owner does.
- A request whose apartment the app cannot tell, unknown or shared by two properties, asks
  "לאיזו דירה הכוונה?" with a button per apartment; tapping one, or writing its name, completes
  the request.
- Only the card the server is waiting on has working buttons. It has an accent border and the
  tag `ממתין לתשובה`, so the next message's target is plain without counting. The latest card of
  each item queued behind it is dashed and faded, tagged `בתור`, with no buttons. The waiting card
  shows last, just above the input box, below the queued ones. An answered card moves to where it
  was answered, with the answer on it, as a done mark for the primary option or the marked chip
  for another, and the reply below it.
- A waiting card about a meter photo, the live one or a queued one, shows a small thumbnail of
  that photo beside its tag, which opens the full-screen viewer. Several photos sent at once each
  get a reply that shows its own photo, including a reply whose serial could not be read. An
  answered card shows none, so a photo appears once, on its latest waiting card.
- A pressed option shows on its card at once, with no bubble of its own. While that answer is
  on its way, the waiting card's buttons are disabled; photo uploads do not disable them.
- When several photos wait for confirmation, only the oldest card has working buttons. When an
  answer finishes one card and the queue moves on to a card shown earlier, that card is shown
  again at the end of the chat, and its copy above loses its buttons.

## Corrections

- Anything already saved is corrected by typing it in a sentence or a number, with or without a
  card on screen: "הקריאה הקודמת היא 843", "מספר המונה היה 2721058, לא 2721056", "דירה 3 נמצאת
  בלאונר 18". No field picker appears.
- A correction shows a card titled `תיקון נתונים שמורים`, ahead of any waiting card. Its lines name
  each changed field (`... · הקריאה: 843 במקום 820`), each record it removes, warnings such as a
  reading lower than the one before it, and every bill line or unbilled stretch whose consumption
  or charge changes, with the new figures beside the old. "אישור" saves it; "בטל" leaves
  everything as it was. Another value typed instead ("לא, 845") replaces the card. A correction
  the app refuses shows no card, only the reason and what to do instead.
- A correction that leaves out its new value ("הקריאה הקודמת לא נכונה") shows a question card
  naming the value on record and how to write the new one; the typed answer fills that field and
  shows the correction card. A typed correction on a card that lacks its value asks the same
  question there, and the next typed value fills that field.
- A question about how to do something gets one sentence on how, with an offer to do it here. A
  message that fits several records lists them. A number typed with no card waiting is asked
  about, and nothing is saved. A request the app does not offer, such as a reminder on a date,
  says so. Any other message gets what the assistant can do, naming the account's apartments; the
  reply is never "לא הבנתי".

## Photos

- The camera button lets the user take a photo or pick existing ones (on a phone, the system
  offers the camera and the gallery); several can be picked at once.
  Each photo is its own turn; several upload together, each shown at once as a local preview.
- A photo the server refuses as too large or of an unsupported type shows a notice asking for
  a smaller JPEG or PNG.
- A photo in the thread opens full screen on a tap; the close button or Escape closes it. A
  photo whose link cannot be fetched shows a placeholder line instead.
- A photo sent from the open page shows its file name as a tooltip, in the thread and on its
  card, until the page is reloaded; the server never receives the name.

## Tariffs

- The owner types the prices of electricity and water in plain words, or photographs a
  previous statement. A card shows the prices, that they include VAT, and the date they apply
  from; "אישור ושמירה" saves them. A typed price or date on the card changes it first.
- A statement's prices apply from the earliest date it shows: its billing period's start, else
  the period's end ("עד 3/10/2026"), else the day it was issued; with no date printed, from the
  day the photo was sent, which the card says can be changed by typing a date.
- A statement whose prices exclude VAT asks for the prices typed.
- A bill saved with no price on record asks for prices, in a card without buttons that waits
  behind any other card; once saved, the reply shows what each such bill line costs. When the
  saved prices start only after the bill, the card says from when, and typing an earlier date
  ("התעריפים בתוקף מלפני שנה") shows those prices from that date, ready to save.

## Delegates

- The owner adds a delegate in a typed sentence ("הוסף את dana@example.com כמורשה"). A card
  titled `הוספת מורשה` names the address and what it will be able to do; "אישור" writes it, and
  the reply says that the address's next Google sign-in lands in this account. An address
  signing in for the first time must also be on the allowed list. An address typed
  on the card replaces the one shown. A request with no address ("הוסף מורשה") shows a card
  asking for it, and the address typed next fills it.
- An address the account cannot take is refused in the reply, with no card: the owner's own
  address, an address already a delegate here, or one that holds data or delegates for another
  owner. The refusal does not say what the other account holds.
- "מי המורשים?" lists the delegates' addresses, or says there are none.
- Removing a delegate shows a card titled `הסרת מורשה` saying the address loses access; "אישור"
  deletes its row, and the reply says its next sign-in opens an empty account of its own.
- A delegate who asks to add, list or remove a delegate is told that only the owner can.
- A delegate may correct or delete only a reading they saved today. Any other correction,
  cancelling or updating a bill, and marking an apartment empty get the same owner-only reply.

## Admin

- The deployment's admin address signs in to its own chat, but manages no meters: the camera
  button is disabled, and the only question it may type is how many readings were recorded each
  day, which it gets over every account. One section per account is headed by the owner's address
  and its total, leaving out accounts with no readings in the period. A place it names is looked
  for in every account; an unknown one offers each apartment as "owner / property / apartment".
  Any other message, and any photo, gets a reply saying what the admin can ask, which is also
  the admin's welcome, shown on the first visit only. Each new day opens with the question for
  the last seven days' count and its reply over every account, and nothing else.

## Day panel

The chat shows one day, today when it opens. On a window at least `sidebar_min_width_px` wide
(900 px in `config/app.json`), a panel beside it, titled with the day's name and date (`היום · יום
ראשון 01/11/2026` for today, `יום שישי 30/10/2026` for an earlier day), shows that day's meter
photos, dated by when they were uploaded, in up to two collapsed sections, each only when it has
lines:

- `קריאות ממתינות · 2`: photos that still need something. A line is the time and the state:
  `לאישור` (a card awaits an answer), `לשליחה` (failed, awaiting a retry) or `בקריאה` (the model has
  not answered yet). Today's section also lists every photo still failed from an earlier day, as
  its date, time and `לשליחה` (`30/10 19:02 · לשליחה`), after today's own lines.
- `קריאות שבוצעו · 7`: readings saved. A line is the time, the property / apartment and the meter
  type.

While a request for tariffs is open, the panel also shows `חסרים תעריפים` above the sections, even
when another card is shown first, and a tap scrolls to the card asking for them.

A tap on a line scrolls the chat to that photo and highlights it for a moment; a line from an
earlier day first moves the chat to that day, where the photo keeps its retry button. The sections
follow the chat with no reload. With neither section for five seconds, the panel says
`לא נקראו מונים היום`, or `לא נקראו מונים ביום זה` on an earlier day; the wait keeps a day whose
messages are still loading from reading as empty.

### Moving between days

Arrows on either side of the day's title move the chat and the panel one day back or forward, and
a tap on the title opens the browser's date picker for any earlier day. No day after today can be
shown, so the forward arrow is disabled on today. While today's thread opens a new account, the
title shows alone, without arrows or date picker. While an earlier day is shown, its title takes
the warning color, and a `היום` button beside it returns to today.

The owner may type or send a photo while an earlier day is shown, for example to correct a
reading saved that day. The composer then says `מוצג 30/10 · שינויים נרשמים היום`: what is sent is
recorded under today, and today's thread shows it too. The earlier day's thread keeps showing the
exchange below its own messages until the owner moves to another day. An earlier day with no
reading has nothing to correct, so its composer is disabled and carries no such note.

The panel opens 18 rem wide. Dragging the border between it and the chat sets its width, and so do
the arrow keys while the border has focus. The panel stays at least 192 px wide and the chat at
least 360 px, and the browser brings the chosen width back on the next visit. The page stops at
72 rem and stays centered in a wider window.

On a narrower window the same day shows as a strip under the header, which stays while the chat
scrolls: the arrows around the day as `היום 01/11` (`30/10` and the `היום` button on an earlier
day), then `חסרים תעריפים` while a request for tariffs is open (tapping as above), then a button
per section, `ממתינות 2` and `בוצעו 7`, each only when it has lines. A tap drops that section's
lines over the chat; a tap on the same button, or outside the lines, closes them with the chat
where it was, and a tap on a line closes them as it scrolls. The section buttons show only their
counts on a window 340 px wide or less, and on an earlier day up to 420 px, so the strip stays one
row on common phone widths.

## Report email

- Once every meter on a bill has a price, the owner gets one email with a PDF of the bill
  attached. When a price is missing at the save, saving the tariff sends the email. Readings send
  nothing.
- The chat says what happened to the report in the same turn, in a line naming the bill as
  `<property> / <apartment>` and its dates: that it was emailed and to which address, which
  prices it still lacks, or that sending failed. A failure shows in the owner's chat too when a
  delegate's answer caused it, and the report goes out on the first chat load of a later day.
  Writing that the address is now verified, or asking for the report again, sends every failed
  report in that turn; the chat names the address instead when it is still unverified, and says
  so when no report is waiting.
- Every email about one apartment has the subject `[<property> / <apartment>] קריאות מונים`, so
  Gmail groups them into one conversation; the dates and the total are in the body.
- The PDF shows the property, the apartment, the bill's dates and the day it was made, then a
  table with a column per meter: start reading, end reading, units, price and cost, a line per
  meter whose tariff changed inside its stretch, and the total.
- A correction that changes a bill's figures sends a corrected report, whose body and top of the
  PDF name the date of the report to ignore. Cancelling a bill whose report was sent sends a
  short email, under the same subject, saying the bill is void.

## Reminder email

On the month's last day each owner gets one email, with no attachment, listing the apartments
not marked vacant that have gone without a reading for their hint or longer, and the meters whose
suggested bill was declined and that are still unbilled; an owner with nothing to list gets none.
It offers to ask for a bill in the chat only when it names such a meter, the one kind of line with
a reading to bill.
[Workers](workers.md) has the schedule and the failure handling.

## Account menu

The header shows the app's name and a menu button. The menu holds the signed-in address and a
sign-out item; a press outside the menu or Escape closes it.
