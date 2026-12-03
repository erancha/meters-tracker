# meters-tracker

[![In production](https://img.shields.io/badge/%F0%9F%8C%90-In%20production-brightgreen.svg)](https://dn6u06azerauv.cloudfront.net)
[![License: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/License-PolyForm%20Noncommercial%201.0.0-blue.svg)](LICENSE)

A Hebrew chat for property owners to bill each apartment, whether one in a building or a housing
unit inside a house, for the water and electricity it uses. The owner takes a photo of a meter,
or gets one from the tenant, and uploads it to the chat. A Claude or OpenAI vision model reads
the meter, and the reading is saved once the owner confirms. The app then shows how much was
used since the previous reading and, once the tariffs are on record, what it costs. A bill, for one
meter or for both, is made when the owner asks for one or accepts the app's suggestion, and the
owner gets it as a PDF by email. If the tenant already pays a fixed monthly amount for a utility
together with the rent, the bill deducts what was prepaid for its period.

**[Walk through a demo chat](https://dn6u06azerauv.cloudfront.net/demo.html)** — an animated
replay of one owner's story on a phone screen, from linking an apartment's meters to the bill
two months later. Its source is `docs/demo/demo.html`, which every deployment publishes
beside the app.

**Contents:** [Overview](#overview) · [Tech stack](#tech-stack) · [Architecture](#architecture) ·
[Getting started](#getting-started) · [Scripts](#scripts) · [Details](#details) ·
[License](#license)

## Overview

- **One chat, in Hebrew**, in the browser. There are no forms: the app proposes, and the owner
  confirms with a button or corrects it in plain words ("the reading is 39269"). On wide windows
  a panel beside the chat lists the day's saved and waiting readings.
- **A meter photo** is read for its serial number and its counter. Nothing is saved until the
  owner confirms, and a photo the app cannot read with certainty is never guessed at: it asks for
  a retake or a typed value.
- **A new meter** is linked to its property and apartment, which the chat creates by name when
  they are new. A new meter in an apartment that already has one of the same kind replaces it.
  An electricity display that shows two numbers is asked about once.
- **Readings that look wrong are questioned**: a second reading on the same day, a value lower
  than the last one (misread, or a reset meter), or a jump far above the meter's usual daily use.
  After each reading the reply shows the consumption since the previous reading and since the
  meter's last bill, and the charge when the tariffs are on record; tariffs are typed in the chat or
  read from a photo of a previous statement.
- **Bills on request.** The owner asks in plain words for a bill of an apartment, for both its
  meters or one, up to any date. Each meter's bill starts where its previous bill ended, so no
  reading is billed twice or skipped. Each meter deducts what the tenant prepays monthly for
  that utility, and the amount to pay is rounded down to a multiple of 10. Once every meter on it
  is priced, the owner gets the bill as a PDF by email. The latest bill can be updated to the
  current tariffs and prepaid amounts and sent again, or cancelled; when its PDF was sent, an
  email says it is void.
- **Suggested bills.** Each apartment has a usual billing rhythm, two months by default. A
  reading of a meter unbilled for that long or longer offers a bill, and the first visit of a day
  names every such meter. A month-end email lists the apartments unread for that long and the
  bills the owner declined when suggested. An apartment marked vacant is left out until its next
  reading.
- **Sign-in** is with a Google account. Only addresses on the operator's allowed list can sign
  up; each gets an account of its own, unless an owner has added it in the chat as a delegate,
  who then works in the owner's account. A delegate's address must be on the list too.

## Tech stack

- **Backend** — Python 3.13 Lambdas on arm64 behind an API Gateway HTTP API, DynamoDB
  tables, a private S3 bucket for photos
- **Frontend** — a React and TypeScript single-page app built with Vite, served from S3 behind
  CloudFront
- **Auth** — Cognito with Google as the only sign-in; a pre-sign-up Lambda enforces the allowed
  list and asks SES to verify each new address, so report mail can reach it
- **Email** — SES sends each bill's report, a PDF drawn with fpdf2, and the month-end reminder
- **Model** — Claude (`claude-opus-5-5`) by default, or an OpenAI model, chosen by one deploy
  setting; each provider's own SDK, each answer parsed into a typed schema; each provider's API
  key in SSM Parameter Store
- **Infrastructure** — CloudFormation stacks, one for Cognito and one for the app, deployed
  by shell scripts; tables and photos retained across stack deletes
- **Tests** — pytest with moto and a fake model; ruff for lint and format; Vitest with Testing
  Library for the frontend; GitHub Actions runs both suites

## Architecture

Nothing runs between requests but a daily scheduled function that sends the month-end reminder.
Each chat turn wakes one Python function, which runs the turn through a scripted conversation
engine: code decides every step and writes every reply, and the model is asked only to read a
photo or to classify a message. The data lives in DynamoDB tables and the photos in S3, both kept
when a stack is deleted.

```mermaid
graph LR
    C((Browser app)) -->|Google sign-in| COG[Cognito]
    COG --> PRE[presignup Lambda]
    C -->|JWT| API[HTTP API]
    API --> L[api Lambda]
    L --> DB[(DynamoDB)]
    L --> S3[(S3 photos)]
    L --> M["Model API (Claude or OpenAI)"]
    L --> SES[SES bill email]
    SCH[Daily schedule] --> REM[reminder Lambda]
    REM --> DB
    REM --> SES
    CF[CloudFront] --> FB[(S3 app files)]
    C --> CF
```

**[Architecture](docs/architecture.md)** continues from here: the full diagram, each entry point,
how the conversation engine queues confirmations, where the data lives and how the code is laid
out.

## Getting started

You need an AWS account, the AWS CLI, `jq`, Python 3.13 and Node 22.

1. `./scripts/init-env.sh` creates the gitignored settings files in `scripts/lib/` from their
   `.example` files. Fill in `aws-config.sh` and `params.sh`; each setting's comment says what it
   holds and whether it is required.
2. Create the Google OAuth client and put its id and secret in `secrets.sh`
   ([Setting up Google](docs/sign-in.md#setting-up-google)).
3. `./scripts/test.sh` runs the backend checks and creates `.venv` on its first run;
   `cd frontend && npm ci && npm test` runs the frontend's.
4. `./scripts/aws-helper.sh --set-model-key anthropic` stores your Anthropic API key.
5. `./scripts/deploy.sh --frontend` deploys the app and prints its address, where you sign in.

`npm run dev` in `frontend/` serves the app locally on port 8000 against the branch's deployed
stacks. [Development](docs/development.md) has the details.

## Scripts

- `init-env.sh` — creates the gitignored settings files under `scripts/lib/` from their
  `.example` files
- `test.sh` — shell syntax check, lint, format check and the backend test suite
- `deploy.sh` — builds the Lambda package and deploys both stacks; `--frontend` also builds and
  publishes the browser app and the demo page, `--frontend-only` does only that
- `aws-helper.sh` — every AWS operation on the deployed stacks: logs and errors, the model
  spend, SES verification, storing a model key, deleting both stacks while keeping the data

Tools that work on the model or one stack's data (evaluations, a replay, an account reset,
backups and their Markdown report) are in [scripts/tools/](scripts/tools/README.md).

## Details

- [Architecture](docs/architecture.md) — what each part is for, the storage and the codebase
- [API endpoints](docs/api.md) — every route, who may call it, what it takes and its limits
- [The conversation engine](docs/conversation.md) — what the app does with a photo, an edit, a
  correction or a message it cannot act on
- [Feature overview](docs/features.md) — what a user sees in the browser app, screen by screen
- [Sign-in](docs/sign-in.md) — how Google sign-in through Cognito works, the Google console
  setup for a new deployment, and who may sign in
- [Design patterns](docs/design-patterns.md) — the shapes the code repeats and what each is for
- [Domain rules](docs/domain-rules.md) — how readings are checked, how bills are made and
  cancelled, and how consumption and charge are computed
- [Workers' responsibilities and flows](docs/workers.md) — the month-end reminder: when it runs,
  whom it emails, and what happens when a send fails
- [Data model](docs/data-model.md) — each table's keys and attributes, the photos' layout and
  what outlives a stack
- [Development & deployment](docs/development.md) — setup, tests, the scripts and the gotchas
- [Decision records](docs/adr/) — why the app is built this way, one decision per record

## License

Source-available under the [PolyForm Noncommercial License 1.0.0](LICENSE). Reading the source,
forking it and running a private deployment are free for anyone, companies included —
[NOTICE](NOTICE) grants that explicitly for evaluating the project or its author. Building a
commercial product or service on it needs a commercial license: erancha@gmail.com.
