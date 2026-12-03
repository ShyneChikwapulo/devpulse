# 1. Record architecture decisions

Status: accepted

## Context

DevPulse is built in small steps and several decisions depend on external services that change.
The reasons behind a decision are easy to lose.

## Decision

Each significant decision gets a short numbered record in docs/adr with a status, the context, the
decision and its consequences. A decision that changes is superseded by a new record instead of
being edited.

## Consequences

The history of why the system looks the way it does stays in the repository next to the code.
