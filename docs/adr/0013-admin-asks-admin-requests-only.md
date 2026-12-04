# 0013. The admin asks admin requests only

- Status: Accepted
- Date: 2026-12-04

## Context

ADR 0009 made the admin an address the stack names, kept in an ordinary account, with a browser
that locked the admin's composer and a backend that refused nothing. No admin operation existed,
so the admin could sign in and do nothing else. The operator wants the admin to see how many
readings were recorded each day in every account, which the admin must type to ask, while the
admin still manages no meters.

## Decision

Sign-in marks the admin on its user (`access.signed_in`), so every turn knows it, not only the
chat response. The engine answers the admin's text only with a readings count, which covers
every account, or with an answer to the place question that count asked; any other message gets
one reply saying what the admin can ask, a new photo gets the same reply and is not stored, and
a failed photo is not read again. Only the admin's place questions are shown to it or answered,
and its welcome is the same reply. The browser opens the admin's text box and keeps its photo
button locked.

## Consequences

- The backend enforces what the admin may do; the browser lock covers photos only.
- An account the admin also owns or works in is out of the admin's reach: its cards neither show
  nor take a choice, and no photo or request from the admin's address reaches its meters.
- A new admin operation is a new intent the engine's admin path answers.
- Supersedes ADR 0009's lock of the admin's composer.
