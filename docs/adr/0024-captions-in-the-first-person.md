# 24. Captions in the first person

Status: accepted

## Context

The first analysis rules rejected any caption in the first person, because a model could claim
experience the author never had, and posts are approved automatically. The owner wants captions
in their own voice, a hook that is visible before LinkedIn cuts a post off with see more, a
question that invites replies, and hashtags on LinkedIn.

## Decision

- The caption stays one field of at most 280 characters. It is in the first person and starts
  with a hook sentence of at most 120 characters. It then gives one or two sentences on what the
  code does and ends with one question about the problem.
- The prompt carries these rules and two example captions. Any provider added later gets the same
  prompt.
- Fixed checks reject a caption that is not in the first person, has a long hook, does not end
  with a question, or uses words that claim experience, such as struggled, hours, finally,
  spent, stuck, proud, learned or took me. A rejected caption makes the post need review, so it
  is never approved automatically. The list of words is a net, not proof, and a false claim the
  list does not name could still get through.
- A person editing a caption may still write anything. The rules only warn.
- The LinkedIn text puts the caption first, then the heading with the costs, then the link, then
  the hashtags. The hashtags are built in code, not by the model: LeetCode, the language, up to
  two techniques from the analysis, and CodingInterview. They are written as LinkedIn hashtag
  templates, which are not escaped.
- Posts that were already analysed keep their captions.

## Consequences

- Every provider is held to the same formula by the same checks, whatever it writes.
- The hook and the question share 280 characters with the description of the code, so captions
  are short.
- The hashtag template comes from LinkedIn's documentation and is tried with the check command
  before it is relied on.
