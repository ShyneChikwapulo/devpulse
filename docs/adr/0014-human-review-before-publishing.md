# 14. Human review before publishing

Status: accepted, implements the approval stage of ADR 0004

## Context

Analyses are checked by fixed rules, but the rules only catch malformed or suspicious answers.
They cannot tell that an explanation is wrong, and a real model answer once passed them with a
stray technique name in the text. Posts also need a way to be declined, and a person sometimes
wants wording that the rules would flag, such as a caption in first person.

## Decision

- Nothing reaches the publisher without an explicit approval. A review command works on the
  posts of one owner: list, show, approve, skip, reopen and edit.
- A post that needs review is approved only with an explicit flag, after its reasons were shown.
  A post without an analysis result cannot be approved, because there is nothing to publish.
- A new status, skipped, means the owner decided not to publish the post. It is added by a
  migration that also keeps the constraint exact. Reversing it turns skipped posts back into
  needs_review. A skipped post that is revised returns to received like any other.
- An edit is stored as a new analysis row from the human provider, so the history of what the
  model said and what the person changed is kept. The publisher will use the newest analysis of
  the current revision. The rules run on an edit for information and never block it. An edit
  makes the post ready again, even if it was approved, so nothing changes after approval
  unnoticed.
- The commands read the same settings as the worker. They are limited to the configured owner,
  and another owner's post reads as not found.

## Consequences

Approval is the only gate, and publishing has to take a snapshot of the content when it starts,
as ADR 0011 already notes. A review screen can be built later on the same functions.
