"""The conversation engine: one turn in, replies and a snapshot out. It records every user action
and every reply in the user's message history, then routes the action: a photo starts the meter
photo flow, a choice goes to the pending item it names once it claims that item, and text is
classified with the first awaiting item's card, when one waits, and a lookup of the account's
records, so an operation or a request names a saved record exactly. The context also lists every
waiting card by its seq with its fields, and the user's recently dropped photos by their message's
at. An edit's operations go to what each names, in this order and in the same turn: the card the
text was classified with, a card behind it, a dropped photo, which is read again from its stored
copy, and
saved records, through a correction. A how-to question, a message fitting several records and a
request the app lacks are answered alike on any card or none, and the card shows again. Any other
answer goes to the card, and with nothing awaiting text is a request (a bill, a bill's cancel or
update, a vacancy, tariffs, a readings list or count); a request names its previous one in the
context, so a follow-up that narrows it repeats it; anything else is answered by ask_back, which
says what the assistant can do or asks a question, and never only that it did not understand. A
standby item (a request for tariffs) waits without blocking the queue: text with nothing awaiting
is classified with its card as context, and only the answers it takes go to it.

The admin manages no meters: a new photo is refused unstored and a failed one is not read again,
its text is classified, and only a readings count, or an answer to the place question that count
asked, is answered; anything else gets the admin reply. Only its place questions are ever shown to
it or answered, and its welcome is that reply.

A question comes first in the queue, whatever its seq, then a place question (which apartment a
request means), then a correction, so the card of a change to saved records never waits behind an
older card, and the answer to a question never reaches a card behind it. At most one of each
waits, since a new one replaces it.

Cards hold copies of saved records, and another person's correction can land while one waits. So
every answer to a waiting card first refreshes it: when its text changed it is shown again and the
answer does nothing, and when its records are gone it is dropped with the reason.

A text or photo is stored before it is handled, so when handling fails the message is marked
failed and a retry handles that same message again, with no second message. A retried photo is
read from its stored copy and keeps the day it was sent as its reading date.

The snapshot is the first awaiting item's card, else the oldest standby item's, plus the seqs of
the items queued behind it and whether a request for tariffs is open, even behind other cards; the
browser shows it and never orders the queue itself. A turn that ends the shown card and moves the
queue to a card shown earlier shows that card again at the end of the chat, so the card the next
message answers is always the latest one. A photo still being read after the api Lambda's time
limit was being read by an invocation that was killed, so the snapshot turns it into a retake card
and the queue clears. "Today" is the injected clock throughout, including the date prefix of every
pending seq and message timestamp, so the once-a-day count and greeting and the reading dates
agree on what day it is.

Flows mark a bill for its report during a turn: a saved bill, a tariff that prices a bill's
last unpriced meter, and a correction that changes a bill, which names the report it replaces.
After the turn's replies the engine sends each marked report that report.missing finds due, and
adds a line to the turn per report: sent, held with the prices the bill lacks, or failed. A
report that fails is logged and never fails the turn, since the bill is already saved; it is
marked on its bill, shown in the owner's chat too when a delegate triggered it, and sent again on
the first chat load of a later day, or at once when a message asks for it, after a check that the
owner's address is a verified SES identity.
"""

import json
import secrets
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import timedelta

from common import account, dates, listing, readings_per_day, report, texts
from common.access import OWNER, User
from common.billing import span
from common.fields import InvalidValue, UnknownField
from common.flows import (
    ASK_BACK_INTENTS,
    ASKED,
    AWAITING,
    CARD_TARGET,
    READING,
    READING_KINDS,
    STANDBY,
    Action,
    AlreadyHandled,
    CardGone,
    Choice,
    MessageFailed,
    Reply,
    Snapshot,
    TurnResult,
    ask,
    ask_back,
    asked_field,
    bill,
    card_reply,
    card_text,
    classify_context,
    correction,
    delegates,
    drop,
    link_meter,
    listed_fields,
    message_context,
    meter_photo,
    place,
    place_question,
    question,
    tariffs,
)
from common.log import get_logger
from common.model import IntentResult, RecordsQuery

logger = get_logger(__name__)


def _classified(intent: IntentResult) -> dict:
    """What the model made of a typed message, as one log line: its intent, operations and the
    arguments it set."""
    # A delegate's address stays out of the logs.
    fields = intent.model_dump(exclude_none=True, exclude={"address"})
    return {
        "event": "classified",
        "intent": fields.pop("intent"),
        "operations": fields.pop("operations"),
        **fields,
    }


__all__ = [
    "Action",
    "AlreadyHandled",
    "Choice",
    "Engine",
    "MessageFailed",
    "Reply",
    "Snapshot",
    "TurnResult",
]

FLOWS = {
    meter_photo.KIND: meter_photo,
    link_meter.KIND: link_meter,
    bill.KIND: bill,
    tariffs.KIND: tariffs,
    correction.KIND: correction,
    question.KIND: question,
    place_question.KIND: place_question,
    delegates.KIND: delegates,
}

# The requests a follow-up may narrow ("only the front apartment"), whose classification the
# message's row keeps for the next typed message.
# Marking vacant writes at once, with no card, so no follow-up may repeat it.
FOLLOWED_INTENTS = ("bill", "cancel_bill", "update_bill", "list_readings", "readings_per_day")
# The requests that only read the account, so a card awaiting its answer does not stand in
# their way.
LISTING_INTENTS = ("list_readings", "list_delegates", "readings_per_day")
# The requests that change what someone else added: a bill or an apartment's vacancy, which a
# delegate leaves to the owner.
OWNER_ONLY_INTENTS = ("cancel_bill", "update_bill", "vacant")

# What the admin's text may do on its waiting place question: answer it or refuse it. A new count
# is a request of its own, which replaces the question when it asks one.
ADMIN_PLACE_ANSWERS = ("choose_option", "edit", "reject")
# How many of the day's latest messages are read to find the user's message before this one; the
# app's replies sit between them, so this reaches past a turn's several replies.
PREVIOUS_LOOKBACK = 20

# The kinds that come first in the queue, in this order, whatever their seq.
FIRST_KINDS = (question.KIND, place_question.KIND, correction.KIND)


# The record name of a dropped photo's id in the classifier's context.
PHOTO_TARGET = "photo"


@dataclass
class Listed:
    """The waiting cards and dropped photos the classifier's context lists, by the id an
    operation names each with after its record name."""

    # Key: pending seq; value: the item, awaiting cards first in queue order, then standby ones
    cards: dict
    # Key: message at; value: the photo's message
    photos: dict


def _held_photos(item) -> list[str]:
    """The image keys a pending item holds: a meter photo's own and those it superseded. A
    tariffs card read from a statement photo holds nothing saved, so the photo stays reopenable,
    and reopening it as a meter's drops the card."""
    data = item["data"]
    if item["kind"] in READING_KINDS:
        own = [] if data["image_key"] is None else [data["image_key"]]
        return [*own, *data["failed_photos"]]
    return []


def _questions_and_corrections_first(items: list[dict]) -> list[dict]:
    """The items in queue order, with any question, then any correction, moved ahead of the
    rest."""

    def rank(item):
        kind = item["kind"]
        return FIRST_KINDS.index(kind) if kind in FIRST_KINDS else len(FIRST_KINDS)

    return sorted(items, key=rank)


def _face(card) -> tuple:
    """What a card shows the person, its version aside: a button keeps its id when its label
    changes with the day, so the labels count too."""
    return card_text(card), card["options"]


class Engine:
    """Runs one user turn against the store, model and files it is built with, and computes the
    snapshot the browser shows after it."""

    def __init__(
        self,
        store,
        model,
        files,
        mailer,
        config: dict,
        lambda_timeout: timedelta,
        model_name: str,
        clock=dates.today,
    ):
        self.store = store
        self.model = model
        self.files = files
        self.mailer = mailer
        self.config = config
        self.lambda_timeout = lambda_timeout
        self.model_name = model_name
        self.clock = clock
        # Key: (apartment id, the bill's created stamp)
        # Value: ISO date of the report this one replaces, or None
        self._reports_due = {}

    def flow(self, item):
        """The module that runs the item's flow."""
        return FLOWS[item["kind"]]

    def report_due(self, apartment_id, created, ignored=None):
        self._reports_due[(apartment_id, created)] = ignored

    def stamp(self) -> str:
        """A sortable, unique key for a pending item or a message: the clock's date, the wall
        time to the microsecond, and a random suffix for two writes in the same microsecond."""
        time_of_day = dates.now().strftime("%H:%M:%S.%f")
        return f"{self.clock().isoformat()}T{time_of_day}_{secrets.token_hex(2)}"

    def turn(self, user, action: Action) -> TurnResult:
        before = self.snapshot(user).card
        if action.retry is not None:
            return self._result(user, before, self._retry(user, action.retry))
        if action.choice is not None:
            return self._result(user, before, self._choose(user, action))
        if action.image is not None and user.admin:
            self._append(user, "user", action.note)
            return self._result(user, before, [Reply(texts.admin_only())])
        if action.image is not None:
            seq = self.stamp()
            image_key = self.files.put_image(user.account, seq, action.image, action.media_type)
            message = self._append(
                user, "user", action.note, image_key=image_key, taken_on=action.taken_on
            )
            sent_on = self.clock().isoformat()
            replies = self._handle(
                user,
                message,
                lambda: meter_photo.start(
                    self,
                    user,
                    seq,
                    image_key,
                    action.image,
                    action.media_type,
                    action.note,
                    sent_on,
                    action.taken_on,
                    message["at"],
                ),
            )
            return self._result(user, before, replies, image_key)
        message = self._append(user, "user", action.text)
        replies = self._handle(user, message, lambda: self._text(user, action, message))
        return self._result(user, before, replies)

    def _result(self, user, before, replies: list[Reply], image_key=None) -> TurnResult:
        """The turn's replies and the snapshot after it, the card it shows rebuilt first. before
        is the card shown when the turn began."""
        reported = self._send_reports(user)
        self._say(user, [*replies, *reported])
        replies = [*replies, *reported, *self._renew_shown(user)]
        snapshot = self.snapshot(user)
        replies.extend(self._show_next(user, before, snapshot.card, replies))
        return TurnResult(replies, snapshot, image_key)

    def _show_next(self, user, before, after, replies: list[Reply]) -> list[Reply]:
        """Shows the card the queue moved on to at the end of the chat, when the turn ended the
        card that was shown and the next one was shown before, higher in the thread, so the card
        the next message answers is always the latest one. A card the turn's replies show is not
        repeated. A shown card that still waits did not end: an older photo whose read finished
        during the turn only moved ahead of it, which several photos sent at once do."""
        if before is None or after is None or after["pending"] == before["pending"]:
            return []
        pending = self.store.pending(user.email)
        if any(
            i["seq"] == before["pending"] and i["status"] in (AWAITING, STANDBY) for i in pending
        ):
            return []
        if any(r.card is not None and r.card["pending"] == after["pending"] for r in replies):
            return []
        shown = [card_reply(after)]
        self._say(user, shown)
        return shown

    def _say(self, user, replies: list[Reply]):
        for reply in replies:
            self._append(user, "assistant", reply.text, reply.card, reply.image_key)

    def _renew_shown(self, user) -> list[Reply]:
        """Rebuilds the card the snapshot shows from the stored records, so a card is never shown
        with records a correction, or anyone else, has changed since: a card that differs is shown
        anew, and one whose records are gone is dropped, saying why, and the card that then shows
        is rebuilt in turn. A card an answer took meanwhile is left to that answer. Returns the
        replies, already recorded."""
        replies, rebuilt = [], set()
        while True:
            card = self.snapshot(user).card
            if card is None or card["pending"] in rebuilt:
                return replies
            rebuilt.add(card["pending"])
            # An answer may finish the item between the snapshot and this read.
            item = {i["seq"]: i for i in self.store.pending(user.email)}.get(card["pending"])
            if item is None:
                continue
            renewed = self._renewal(user, item, [], claim=True)
            if renewed is None:
                return replies
            self._say(user, renewed)
            replies.extend(renewed)

    def _send_reports(self, user) -> list[Reply]:
        """Sends the report of each marked bill that is due; a line per report for the turn."""
        due, self._reports_due = self._reports_due, {}
        return [
            self._send_report(user, apartment_id, created, ignored)
            for (apartment_id, created), ignored in due.items()
        ]

    def _send_report(self, user, apartment_id, created, ignored) -> Reply:
        """Sends one bill's report to the account's owner, or says which prices it still lacks.
        Any failure is the report's alone: the turn goes on, and the bill keeps the mark that a
        later chat load sends it again by, until a send succeeds."""
        apartment, prop = place(self, user, apartment_id)
        [due] = [b for b in self.store.bills(user.account, apartment_id) if b["created"] == created]
        names = (prop["name"], apartment["name"], *span(due))
        try:
            gaps = report.missing(due)
            if gaps:
                logger.info(
                    "bill report held apartment=%s bill=%s missing=%s", apartment_id, created, gaps
                )
                return Reply(texts.report_held(*names, [texts.report_gap(t) for t in gaps]))
            built = report.build(self, user, apartment_id, due, ignored)
            report.send(built, self.mailer, user.account)
        except Exception:
            logger.exception(
                "sending a bill report failed apartment=%s bill=%s", apartment_id, created
            )
            self.store.update_bill(
                user.account, apartment_id, created, report_failed=True, report_ignored=ignored
            )
            failed = texts.report_failed(*names, user.account)
            if user.role != OWNER:
                owner = User(email=user.account, account=user.account, role=OWNER)
                self._append(owner, "assistant", failed)
            return Reply(failed)
        self.store.update_bill(
            user.account,
            apartment_id,
            created,
            remove=("report_failed", "report_ignored"),
            report_sent_at=self.stamp(),
        )
        return Reply(texts.report_sent(*names, user.account))

    def _failed_reports(self, user) -> list[tuple[str, dict]]:
        """Every (apartment id, bill) a failed send marked."""
        return [
            (apartment["id"], b)
            for apartment in self.store.apartments(user.account)
            for b in self.store.bills(user.account, apartment["id"])
            if "report_failed" in b
        ]

    def _resend_failed_reports(self, user) -> list[Reply]:
        """Sends again every report a failure marked on its bill."""
        return [
            self._send_report(user, apartment_id, b["created"], b["report_ignored"])
            for apartment_id, b in self._failed_reports(user)
        ]

    def _resend_on_request(self, user) -> list[Reply]:
        """Answers a message asking to send the failed reports now. An owner's address that is
        not a verified SES identity yet is named and nothing is sent, since the SES sandbox
        would refuse every send again."""
        if not self._failed_reports(user):
            return [Reply(texts.no_failed_reports())]
        if not self.mailer.verified(user.account):
            return [Reply(texts.address_unverified(user.account))]
        return self._resend_failed_reports(user)

    def _handle(self, user, message, handler) -> list[Reply]:
        """Runs a stored message's handler; any failure marks the message and raises
        MessageFailed, except AlreadyHandled, which leaves the message as it is."""
        try:
            return handler()
        except AlreadyHandled:
            raise
        except Exception as error:
            self.store.mark_message_failed(user.email, message["at"])
            raise MessageFailed(message["at"]) from error

    def _retry(self, user, at) -> list[Reply]:
        """Handles a failed message again; a request that lost the claim is AlreadyHandled."""
        if not self.store.claim_failed_message(user.email, at, self.stamp()):
            raise AlreadyHandled(f"message {at} is not marked failed")
        message = self.store.message(user.email, at)
        if message["image_key"] is None:
            return self._handle(
                user, message, lambda: self._text(user, Action(text=message["text"]), message)
            )
        if user.admin:
            return self._handle(user, message, lambda: [Reply(texts.admin_only())])
        return self._handle(user, message, lambda: self._photo_again(user, message))

    def _photo_again(self, user, message, reopen=None) -> list[Reply]:
        image, media_type = self.files.get_image(message["image_key"])
        sent_on = message["at"][: len("YYYY-MM-DD")]
        return meter_photo.start(
            self,
            user,
            self.stamp(),
            message["image_key"],
            image,
            media_type,
            message["text"],
            sent_on,
            # taken_on is absent on a photo message stored without one.
            message.get("taken_on"),
            message["at"],
            reopen,
        )

    def _reopen(self, user, at, operations) -> list[Reply]:
        """Reads the dropped photo of the message at at again with the operations' fields, once
        it may be reopened and they all fit; a value that does not fit is asked for."""
        state = account.load(self.store, user.account, user.role)
        messages = {m["at"]: m for m in self._reopenable(user, state)}
        if at not in messages:
            return [Reply(texts.photo_not_reopenable())]
        message = messages[at]
        try:
            reopen = meter_photo.reopening(
                operations, self.clock(), account.photo_kind(message["reading"])
            )
        except UnknownField:
            return [Reply(texts.photo_help())]
        except InvalidValue as error:
            return question.start(self, user, operations, error)
        return self._photo_again(user, message, reopen)

    def _choose(self, user, action: Action) -> list[Reply]:
        item, label = self._claim(user, action.choice)
        answered = {"pending": action.choice.pending, "version": action.choice.version}
        self._append(user, "user", label, choice=answered)
        return self._answer(user, item, action)

    def _answer(self, user, item, action: Action) -> list[Reply]:
        """Gives a waiting card its answer unless the records it copies changed since it was
        shown: a card whose text or buttons differ now is shown again and nothing else is done,
        since the answer was to the old one."""
        renewed = self._renewal(user, item, [Reply(texts.card_changed())])
        if renewed is not None:
            return renewed
        return self.flow(item).answer(self, user, item, action)

    def _renewal(self, user, item, lead: list[Reply], claim=False) -> list[Reply] | None:
        """Rebuilds the item's card from the stored records: None when it shows what it showed;
        else why it was dropped, when its records are gone, or lead then the card shown anew.
        Its copies are stored only when that shows it. With claim, an item no answer has claimed
        is claimed before it is written, and [] says another request claimed it first."""
        shown = _face(self.flow(item).card(item))
        gone = self._refresh(user, item, claim)
        if gone is not None:
            return gone
        flow = self.flow(item)
        if _face(flow.card(item)) == shown:
            return None
        if claim and not self._claimed(user, item):
            return []
        return [*lead, *ask(self, user, item, item["step"], flow.card)]

    def _claimed(self, user, item) -> bool:
        """Advances the item's version as an answer's claim does, so a write that follows cannot
        bring back an item a concurrent answer took and finished; False when it did."""
        if not self.store.claim_pending(user.email, item["seq"], item["version"], item["status"]):
            return False
        item["version"] += 1
        return True

    def _refresh(self, user, item, claim=False) -> list[Reply] | None:
        """Refreshes the item's copies; when its records are gone, drops it and returns why, or
        [] when claim is set and another request claimed it first. A refresh that moves the item
        to another step forgets the field its card asked for, which the new step may not have."""
        step = item["step"]
        try:
            self.flow(item).refresh(self, user, item)
        except CardGone as gone:
            if claim and not self._claimed(user, item):
                return []
            return drop(self, user, item, [Reply(gone.text)])
        if item["step"] != step:
            item.pop(ASKED, None)
        return None

    def _reopenable(self, user, state) -> list[dict]:
        """The user's photo messages a typed correction may read again: dropped, stored under this
        account, since an address keeps its messages when it moves to another, and held by no
        saved reading, tariff or waiting item, so a photo is never counted twice."""
        held = {
            key
            for serial in state.readings
            for r in state.readings[serial]
            for key in [r["image_key"], *r.get("failed_photos", [])]
        }
        held.update(t["source_image_key"] for t in state.tariffs)
        held.update(key for i in self.store.pending(user.email) for key in _held_photos(i))
        return [
            m
            for m in self.store.photo_messages(user.email)
            if m["reading"]["state"] == "dropped"
            and m["image_key"].startswith(f"{user.account}/")
            and m["image_key"] not in held
        ]

    def _listed(self, user, state) -> Listed:
        """The waiting cards, and the dropped photos sent in the last correction_dropped_photo_days
        days, today included: an older photo is rarely the one a message means."""
        cards = [*self._awaiting(user), *self._with_status(user, STANDBY)]
        days = self.config["correction_dropped_photo_days"]
        since = (self.clock() - timedelta(days=days - 1)).isoformat()
        photos = sorted(self._reopenable(user, state), key=lambda m: m["at"])
        recent = [m for m in photos if m["at"][:10] >= since]
        return Listed({i["seq"]: i for i in cards}, {m["at"]: m for m in recent})

    def records(self, user) -> tuple[str, Listed, Callable[[RecordsQuery], str]]:
        """What the classifier is given with the user's typed text: the block of waiting cards
        and dropped photos, the cards and photos it lists, and the lookup of saved records over
        the account loaded for the turn."""
        state = account.load(self.store, user.account, user.role)
        listed = self._listed(user, state)
        block = account.listed_context(
            {
                seq: listed_fields(self.flow(item).card(item), self.flow(item).form(item))
                for seq, item in listed.cards.items()
            },
            {at: message["reading"] for at, message in listed.photos.items()},
        )
        return block, listed, self.finder(state)

    def finder(self, state) -> Callable[[RecordsQuery], str]:
        """The find_records lookup over the account the turn loaded."""
        limit = self.config["correction_recent_readings"]
        return lambda query: account.lookup(state, query, limit)

    def _keep_classified(self, user, message, intent: IntentResult):
        """Keeps on a typed request's message what it was classified as, for the next message's
        context."""
        classified = intent.model_dump(exclude_none=True, exclude={"operations"})
        self.store.set_message_classified(user.email, message["at"], classified)

    def _previous_request(self, user, message) -> str | None:
        """The context line of the user's typed message just before message, the same day, when
        it was a request whose classification its row keeps; None otherwise."""
        today = message["at"][: len("YYYY-MM-DD")]
        earlier = [
            m
            for m in self.store.messages(user.email, today, limit=PREVIOUS_LOOKBACK)
            if m["role"] == "user" and m["at"] < message["at"]
        ]
        if not earlier or "classified" not in earlier[-1]:
            return None
        previous = earlier[-1]
        return texts.previous_request(previous["text"], IntentResult(**previous["classified"]))

    def _text(self, user, action: Action, message) -> list[Reply]:
        if user.admin:
            return self._admin_text(user, action, message)
        records, listed, find = self.records(user)
        awaiting = self._awaiting(user)
        if awaiting:
            item = awaiting[0]
            return self._dispatch(
                user,
                self._classify(action, records, find, item),
                lambda intent: self._answer(user, item, replace(action, intent=intent)),
                listed,
                item,
            )
        standby = self._with_status(user, STANDBY)
        if not standby:
            previous = self._previous_request(user, message)
            intent = self._classify(action, records, find, previous=previous)
            if intent.intent in FOLLOWED_INTENTS:
                self._keep_classified(user, message, intent)
            return self._dispatch(user, intent, lambda i: self.request(user, i), listed)
        item = standby[0]
        flow = self.flow(item)

        def answer(intent):
            """A standby card's text has nothing copied, so only a gone item stops the answer."""
            if intent.intent not in flow.STANDBY_ANSWERS:
                return self.request(user, intent)
            gone = self._refresh(user, item)
            return flow.answer_standby(self, user, item, intent) if gone is None else gone

        return self._dispatch(
            user, self._classify(action, records, find, item), answer, listed, item
        )

    def _admin_text(self, user, action: Action, message) -> list[Reply]:
        """The admin's text: an answer to its waiting place question, or a readings count; any
        other message gets the admin reply."""
        records, _, find = self.records(user)
        awaiting = self._awaiting(user)
        item = awaiting[0] if awaiting else None
        previous = None if item is not None else self._previous_request(user, message)
        intent = self._classify(action, records, find, item, previous)
        if item is not None and intent.intent in ADMIN_PLACE_ANSWERS:
            return self._answer(user, item, replace(action, intent=intent))
        if intent.intent != "readings_per_day":
            return [Reply(texts.admin_only())]
        if item is None:
            self._keep_classified(user, message, intent)
        return self.request(user, intent)

    def _classify(self, action: Action, records: str, find, item=None, previous=None):
        """What the model makes of typed text, given the waiting cards and photos, the lookup of
        saved records, item's card when there is one, and the previous request's line."""
        card_context = None
        if item is not None:
            flow = self.flow(item)
            card_context = classify_context(flow.card(item), flow.form(item), asked_field(item))
        context = message_context(records, card_context, previous)
        intent = self.model.classify(action.text, context, self.clock(), find)
        logger.info(json.dumps(_classified(intent), ensure_ascii=False))
        return intent

    def _dispatch(self, user, intent, answer, listed: Listed, item=None) -> list[Reply]:
        """Sends an edit's operations to what each names, and the rest of the intent to answer,
        which takes the part on item, the card the text was classified with. A card id that
        listed lacks is left to the correction, which answers it as any unknown id, and a photo
        id to the reopen, which refuses one it may not read again. When only the correction
        answers and shows no card of its own, item's card shows again, as a card edit that
        changes nothing does. The intents answered alike everywhere, those of ask_back and a
        request to send the failed reports again, skip answer; item's card shows again after
        their reply. A listing asked while item's card awaits its answer skips answer too, and
        the card shows again after it, unless the listing asked which place it means with a
        card of its own."""
        if intent.intent in (*ASK_BACK_INTENTS, "resend_reports"):
            if intent.intent == "resend_reports":
                replies = self._resend_on_request(user)
            else:
                replies = ask_back(self, user, intent)
            shown = [] if item is None else [card_reply(self.flow(item).card(item))]
            return [*replies, *shown]
        if intent.intent in LISTING_INTENTS and item is not None and item["status"] == AWAITING:
            replies = self.request(user, intent)
            if any(reply.card is not None for reply in replies):
                return replies
            return [*replies, card_reply(self.flow(item).card(item))]
        if intent.intent != "edit":
            return answer(intent)
        on_item, on_records = [], []
        # Key: seq of a card behind item; value: its operations, aimed at the card
        behind = {}
        # Key: at of a dropped photo; value: its operations
        photos = {}
        for operation in intent.operations:
            record, _, rest = operation.target.partition("|")
            if record == PHOTO_TARGET:
                photos.setdefault(rest, []).append(operation)
                continue
            if operation.target == CARD_TARGET:
                shown = item
            elif record == CARD_TARGET and rest in listed.cards:
                shown = listed.cards[rest]
                operation = operation.model_copy(update={"target": CARD_TARGET})
            else:
                on_records.append(operation)
                continue
            if shown is None or shown["seq"] == item["seq"]:
                on_item.append(operation)
            else:
                behind.setdefault(shown["seq"], []).append(operation)
        replies = []
        if on_item or not (behind or photos or on_records):
            replies += answer(intent.model_copy(update={"operations": on_item}))
        for seq, operations in behind.items():
            edited = intent.model_copy(update={"operations": operations})
            replies += self._answer(user, listed.cards[seq], Action(intent=edited))
        for at, operations in photos.items():
            replies += self._reopen(user, at, operations)
        if on_records:
            replies += correction.start(self, user, on_records)
            shown_none = all(reply.card is None for reply in replies)
            if item is not None and not on_item and shown_none:
                replies.append(card_reply(self.flow(item).card(item)))
        return replies

    def _claim(self, user, choice: Choice) -> tuple[dict, str]:
        """The awaiting item a choice answers, with the chosen option's label. The item is
        claimed by advancing its version, so of two requests carrying one card exactly one
        proceeds. Raises AlreadyHandled when the item no longer shows that card or the card has
        no such option."""
        item = {i["seq"]: i for i in self._pending(user)}.get(choice.pending)
        if item is None or item["status"] != AWAITING or item["version"] != choice.version:
            raise AlreadyHandled(f"pending item {choice.pending} no longer shows that card")
        options = self.flow(item).card(item)["options"]
        labels = {o["id"]: o["label"] for o in options}
        if choice.option not in labels:
            raise AlreadyHandled(f"option {choice.option} is not on the card")
        if not self.store.claim_pending(user.email, item["seq"], item["version"], AWAITING):
            raise AlreadyHandled(f"pending item {choice.pending} was claimed by another request")
        item["version"] += 1
        return item, labels[choice.option]

    def request(self, user, intent) -> list[Reply]:
        if user.admin and intent.intent != "readings_per_day":
            return [Reply(texts.admin_only())]
        if user.role != OWNER and intent.intent in OWNER_ONLY_INTENTS:
            return [Reply(texts.owner_only())]
        if intent.intent == "bill":
            return bill.request(self, user, intent)
        if intent.intent == "cancel_bill":
            return bill.cancel(self, user, intent)
        if intent.intent == "update_bill":
            return bill.update(self, user, intent)
        if intent.intent == "list_readings":
            return listing.request(self, user, intent)
        if intent.intent == "readings_per_day":
            return readings_per_day.request(self, user, intent)
        if intent.intent == "vacant":
            return bill.mark_vacant(self, user, intent)
        if intent.intent == "set_tariffs":
            return tariffs.request(self, user, intent)
        if intent.intent in ("add_delegate", "list_delegates", "remove_delegate"):
            return delegates.request(self, user, intent)
        return ask_back(self, user, intent)

    def route(self, user, operations) -> list[Reply]:
        """Sends operations that each name their own target, as an answered question's do, to
        what each names, as an edit typed with no card on screen would go."""
        intent = IntentResult(intent="edit", operations=operations)
        state = account.load(self.store, user.account, user.role)
        listed = self._listed(user, state)
        return self._dispatch(user, intent, lambda i: self.request(user, i), listed)

    def _awaiting(self, user) -> list[dict]:
        return _questions_and_corrections_first(self._with_status(user, AWAITING))

    def _with_status(self, user, status) -> list[dict]:
        return [i for i in self._pending(user) if i["status"] == status]

    def _pending(self, user) -> list[dict]:
        """The user's pending items; for the admin only its place questions, so a card of an
        account the admin also owns never shows."""
        pending = self.store.pending(user.email)
        return [i for i in pending if i["kind"] == place_question.KIND] if user.admin else pending

    def snapshot(self, user) -> Snapshot:
        pending = self._pending(user)
        for item in pending:
            if item["status"] == READING and meter_photo.stalled(self, item):
                meter_photo.ask_retake(self, user, item)
        queue = [i for i in pending if i["status"] in (READING, AWAITING, STANDBY)]
        missing = any(i["kind"] == tariffs.KIND and i["step"] == tariffs.ASK for i in queue)
        shown = _questions_and_corrections_first([i for i in queue if i["status"] == AWAITING]) or [
            i for i in queue if i["status"] == STANDBY
        ]
        if not shown:
            return Snapshot(None, [i["seq"] for i in queue], missing)
        first = shown[0]
        behind = [i["seq"] for i in queue if i["seq"] != first["seq"]]
        return Snapshot(self.flow(first).card(first), behind, missing)

    def load(self, user, day=None) -> tuple[list[dict], Snapshot]:
        """The messages of day, today when None, with the snapshot, its card rebuilt first. An
        address with no message at all gets the welcome. The first load of today, the first
        visit's included, then adds a question for the readings count of the last days, kept as a
        request a follow-up can narrow, with its reply and, except for the admin, the greeting
        when a meter has gone unbilled past its apartment's hint and the failed reports sent
        again."""
        today = self.clock().isoformat()
        day = today if day is None else day
        self._renew_shown(user)
        messages = self.store.messages(user.email, day)
        opens_today = day == today and not messages
        if not self.store.has_messages(user.email):
            messages.append(self.greet(user))
        if opens_today:
            opening = readings_per_day.opening(self, user)
            if opening is not None:
                question = self._append(user, "user", opening.question)
                self._keep_classified(user, question, opening.asked)
                messages.append(question)
                messages.append(self._append(user, "assistant", opening.reply))
            if not user.admin:
                messages.extend(self._reminders(user))
        return messages, self.snapshot(user)

    def _reminders(self, user) -> list[dict]:
        """Writes the greeting naming the meters unbilled too long, if any, and the replies of the
        failed reports sent again."""
        written = []
        due = bill.due_for_bill(self, user)
        if due:
            written.append(self._append(user, "assistant", texts.greeting(due, self.clock())))
        for reply in self._resend_failed_reports(user):
            written.append(self._append(user, "assistant", reply.text))
        return written

    def earlier_failed(self, user, day=None) -> list[dict]:
        """The user's photos from days before today still marked failed, oldest first, when day
        is today or None; empty for an earlier day. Today's view lists them, so a photo that
        failed on an earlier day stays reachable after its day has passed."""
        today = self.clock().isoformat()
        if day not in (None, today):
            return []
        return [
            m
            for m in self.store.failed_messages(user.email)
            if m["image_key"] is not None and m["at"] < today
        ]

    def greet(self, user) -> dict:
        """Writes the welcome for the account user works in, as that user's role there."""
        if user.admin:
            return self._append(user, "assistant", texts.admin_only())
        return self._append(user, "assistant", texts.welcome(user.role, user.account))

    def _append(
        self, user, role, text, card=None, image_key=None, choice=None, taken_on=None
    ) -> dict:
        """Records one message. A user's choice is recorded as the chosen option's label, with
        choice naming the card it answered by pending seq and version. A photo keeps the day it
        was taken, so a retry dates its reading as the first read did."""
        message = {
            "at": self.stamp(),
            "role": role,
            "text": text,
            "card": card,
            "image_key": image_key,
            "pdf_key": None,
            "choice": choice,
            "taken_on": taken_on,
        }
        self.store.append_message(user.email, message)
        return message
