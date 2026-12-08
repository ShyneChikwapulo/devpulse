# 13. Gemini through the Interactions API, over plain HTTP

Status: accepted, implements ADR 0012

## Context

Google's documentation disagreed with itself about request shapes, so the adapter was written
against real responses. A probe on 2026-12-08 found that gemini-3.8-flash answered 503 for high
demand on every shape, while gemini-3.5-flash worked on three: generateContent with the new
responseFormat nesting, generateContent with the classic fields, and the Interactions API. A
request for gemini-3.5-flash was reported as served by gemini-3.6-flash, so a model name is an
alias that moves. A 5-token answer used 177 thinking tokens, and thinking counts against quotas.
Error bodies have two shapes, and only the Interactions failure carried a Retry-After header.

## Decision

- Use the Interactions API, which Google recommends for new work, with store set to false so
  requests are not kept. Switching to generateContent later means replacing one file.
- Use plain HTTP, not Google's client. The client retries on its own, which would hide failures
  from the job queue that already retries, postpones and records them. The key travels in a
  header only and is removed from every error message.
- Map failures to the three provider errors. 429 is rate limited, with Retry-After when sent.
  408 and every 5xx and network failure are unavailable. Every other status is rejected. An
  interaction that did not complete is unavailable, and a completed one without text becomes an
  empty reply, which the analysis service sends to review instead of retrying.
- Store the model the response reports, and count output tokens as answer plus thinking tokens.
- The default model is gemini-3.5-flash and DEVPULSE_GEMINI_MODEL changes it.

## Consequences

The Interactions API was still described as beta in places, so the reader is defensive and the
tests use the real response shape. A provider outage lasting more than about eight minutes uses
up the five attempts and the job ends dead. The post returns to received, and --queue-analysis
queues it again. No temperature is set. Results from an alias that moves are comparable only by
the stored model name.

## First live run

On 2026-12-08 the first real analysis, of Palindrome Number, took five attempts through 503
responses and a 90 second read timeout, which is every attempt a job has. The answer was right
about the complexities but exposed two gaps. The two calls described the same cost in different
quantities, O(log10 x) and O(d), and the comparison ignored neither the logarithm base nor the
choice of variable. The explanation also began with a stray technique name that no rule caught.
The comparison now ignores the base of logarithms, the prompt asks for complexity in the inputs
themselves, and two rules flag leading whitespace in the approach and hyphenated technique names
in the prose that the technique list does not include. A disagreement that remains is sent to
review on purpose. Retry limits for a busy provider are still to be tuned.

## Quota

A 429 on 2026-12-08 reported a limit of 20 requests per day on the free tier for the model that
really served the request, with a wait of 21 hours. One post needs two requests, so at most ten
posts a day fit, and only if no request is wasted. A failed second call used to fail the job, so
the next attempt repeated the first call. The first answer is now kept and the post goes to
review with the reason that the cross-check was unavailable. A wait asked for by the provider is
read from the Retry-After header or from the message text and is honoured for up to 26 hours,
because retrying every hour against a daily quota only adds failed requests. A second provider
for failover, and as an independent second opinion, is the next step.
