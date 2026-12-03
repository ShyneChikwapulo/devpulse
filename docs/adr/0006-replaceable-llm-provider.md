# 6. Keep the LLM provider replaceable and treat output as untrusted

Status: accepted

## Context

Free tiers, model names and prices change often. Explanations must be accurate, and a model cannot
know the author's personal experience.

## Decision

- Analysis uses a provider interface. The first adapter targets a free-tier Flash-class Gemini
  model, chosen by evaluation on the author's own solutions rather than by reputation. Model ids
  are pinned.
- Output is structured and validated. Every complexity claim must reference the lines of code that
  justify it, and DevPulse checks that those lines exist. Low confidence or disagreement sends the
  post to review instead of publishing it.
- Submitted code is treated as data, not instructions, and the model has no tools.
- Captions state facts about the solution. Personal commentary appears only when the author
  supplies it.

## Consequences

Switching provider is an adapter change. An evaluation set of real solutions guards against
regressions when models are updated or retired.
