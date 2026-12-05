# Data model

This document details the tables and the files bucket that [Architecture](architecture.md#storage)
summarizes: each table's keys and attributes, where photos are stored, and how the data outlives a
stack. Every table is read and written through `src/common/store.py` alone, with strongly consistent
reads ([Data access behind one gateway](design-patterns.md#data-access-behind-one-gateway)), and the
files bucket through `src/common/files.py`.

Nine DynamoDB tables, billed per request, each holding one kind of record under a string partition
key `pk` and sort key `sk` (`access` has no sort key). The account id is the owner's lowercase
email. Requests query by account or address; the only scans the deployed functions make are of
`access`, which is keyed by address alone: listing an owner's delegates, and the reminder Lambda
listing every owner ([Workers](workers.md)). Scripts run by the owner with their own credentials
scan: `scripts/tools/reset-account.sh` finds every row one account owns in each
table, `scripts/tools/backup-restore.sh` copies every table and the files bucket to a local folder
and back, and a real-model check reads the readings that carry failed photos
([Tests](development.md#backend-tests)).

- `access` — pk address, no sk: `email`, `account`, `role` (`owner` or `delegate`).
- `properties` — pk account, sk id: `name`.
- `apartments` — pk account, sk id: `property_id`, `name`, `hint_months` (the bill rhythm the
  app suggests, 1 to 24 months), `prepaid_electricity` and `prepaid_water` (whole shekels the
  tenant prepays each month for that utility, null for none), `vacant` (set by "the apartment is
  empty", cleared by its next saved reading), `bill_declined_on` (the day the owner last
  declined a suggested bill, null once a bill is saved).
- `meters` — pk account, sk serial: `apartment_id`, `type` (`water` or `electricity`),
  `display_choice`, `label_hint`, `meter_model` (the maker and model printed on the meter as the
  photo that linked it read them; null, or absent on a row, when none was read), `retired_at`,
  `replaces` (the serial of the meter it replaced), `billed_to` (the `date#seq` key of the end
  reading of its latest bill, null until billed), and after a correction renames or merges it,
  `former_serials`.
- `bills` — pk `account#apartment_id`, sk created timestamp: `meters` (one line per meter:
  `serial`, `type`, `start` and `end` as reading keys, `units`, `price`, `amount`,
  `tariff_changed`, `prepaid` (the monthly amount it was billed with, null for none) and
  `allowance`), `total`, `due` (after allowances) and `to_pay` (rounded down to tens), all null
  while a line has no price, `report_sent_at`, and while its
  report waits to be sent again, `report_failed` and `report_ignored` (the date of the report
  it replaces, or null).
- `readings` — pk `account#serial`, sk `date#seq`: `value`, `image_key`, `recorded_by`,
  `resets`, and only when set, `late` (dated on or before the meter's billing start, so no bill
  counts it), `failed_photos` (the keys of the photos the model failed on) and `model` (the
  model that failed).
- `tariffs` — pk account, sk effective date: `electricity_per_kwh`, `water_per_m3` (either
  null when that type is unpriced), `source_image_key` (the statement photo, or null when
  typed).
- `pending` — pk address, sk seq: `kind`, `status`, `step`, `version`, `data`.
- `messages` — pk address, sk timestamp: `role`, `text`, `card`, `image_key`, `pdf_key`, `choice`,
  `taken_on` (the day a photo's EXIF says it was taken, null when it names none or the message is no
  photo; absent on a row, read as null). A choice is recorded as a user message whose `text` is the
  option's label and whose `choice` is `{pending, version}` of the card it answered; on any other
  message it is null. A text or photo whose handling failed also holds `failed`, until a retry
  clears it, and a
  retried one holds `retried_at`, the stamp of its latest retry. A meter photo's message holds
  `reading` once the model has answered: `state` (`awaiting`, `saved` or `dropped`), `meter_type`,
  `apartment` and `property`, updated each time the photo's flow shows a card or ends. A typed
  request (bill, cancel, update or readings list) holds `classified`, the intent and arguments
  the model returned, which the next typed message of the day is classified with.

Photos are stored at `<account>/images/<seq>.jpg` (or `.png`) in the files bucket; the account
prefix is what `GET /files/{key+}` checks.

The tables and the files bucket survive a stack delete: tables are retained, deletion-protected and
point-in-time recoverable; the bucket is retained and versioned, and a noncurrent version expires
after 30 days. `deploy.sh` refuses to create the app stack while such leftovers exist
([ADR 0006](adr/0006-retain-data-on-delete.md)).
