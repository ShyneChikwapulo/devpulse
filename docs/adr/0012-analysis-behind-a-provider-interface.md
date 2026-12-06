# 12. Analysis behind a provider interface, checked by fixed rules

Status: accepted, implements ADR 0006

## Context

Posts need an explanation of the approach and its complexity that is accurate. A model cannot be
trusted to grade itself, free tiers have rate limits that reset daily, and Google's own
recommendation for its API changed while this was being built. The Interactions API is now the
recommended one and generateContent is called legacy but supported. Interactions stores requests
unless told not to, and its documentation shows two different response_format shapes.

## Decision

- Analysis calls a provider through a small interface that takes a system prompt, a user prompt
  and a JSON schema and returns text. Providers raise one of three errors: rate limited,
  unavailable or rejected. The first Gemini adapter is a separate change, written against the
  current documentation and a recorded response, with request storage switched off.
- The model returns structured output: the approach, time and space complexity each with the line
  numbers that justify them, techniques from a fixed list, a factual caption, confidence and
  concerns. The prompt treats the code as data, numbers its lines and fences it with a fence
  longer than any run of backticks in the code.
- Fixed rules decide whether a result is ready or needs review. Cited lines must exist and not be
  blank, Big-O must be readable, unknown techniques are dropped, a caption in first person or
  over 280 characters is refused, and low confidence or any concern needs review.
- A second call asks only for the two complexities, without the first answer. A different answer
  needs review. It comes from the same model, so it catches inconsistency, not shared mistakes.
- Analyses are stored per post revision and kept when regenerated. A result is applied only if the
  post is still on the revision that was analysed.
- A rate limit postpones the job without using an attempt. An unreachable provider retries with
  backoff. A provider that rejects the request makes the job dead and frees the post.
- Nothing is configured by default, so posts stay received until a provider is chosen. A command
  flag queues analysis for posts that are waiting.

## Consequences

Providers are replaceable. The rules are the only trusted part, so every answer from a model is
reviewed before a post can be published, and the manual approval stage stays in place on top.
A postponed job can wait indefinitely when a limit never lifts, and it stays visible in the jobs
table with the reason.
