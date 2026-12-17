# 26. Fallback provider

Status: accepted

## Context

When Gemini is overloaded or out of quota, analysis waits. Waiting is safe, since jobs now get
twelve attempts, but a daily quota can hold a post back for a day. One more provider can answer
in the meantime.

## Decision

- A second provider, Cloudflare Workers AI, answers when the first is rate limited or unavailable.
  It is chosen with DEVPULSE_FALLBACK_PROVIDER and is off by default.
- It is called over plain HTTP, like Gemini, with the model path in the URL and a JSON schema in
  the request. The default model is llama-3.3-70b-instruct-fp8-fast, which the JSON mode page
  lists as supported. The answer is read from the chat layout, with the older response layout as
  a second reading.
- A rejection, such as bad credentials, never falls back, because it points at a bug.
- When both providers are busy, the error with the shorter wait is raised, so a short blip is not
  stretched to the other provider's daily quota.
- Every reply that came from the fallback is marked, and the analysis then adds a reason, so the
  post needs review and is never approved automatically. It passes the same code checks as any
  other answer.
- The free allowance is 10,000 neurons a day. Each call logs the neurons Cloudflare reports.
- The account id is added to what the logs hide, and the token and account id are removed from
  provider error messages.

## Consequences

- The shared style guide and examples already live in the prompt, so the fallback follows the
  same caption formula without a separate file.
- A smaller model can return output that matches the schema and still makes no sense, as a probe
  showed on a toy prompt. The review hold and the code checks are what stand between that and a
  published post.
- How Cloudflare reports an exhausted free allowance or a capacity error is not documented, so
  errors are mapped by status code only. The first real case may show that a mapping needs to
  change.
- The real analysis schema and prompt still need a live check against Cloudflare.
