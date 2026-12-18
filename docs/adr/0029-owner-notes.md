# 29. Owner notes in a post

Status: accepted

## Context

The caption is written by a model from the code, and it may only say what the code shows. The
owner sometimes has something to add that the code cannot show, such as what was tried first.

## Decision

- The owner writes a comment on its own line in the solution, starting with the word note and a
  colon, with // or # or --. For example: // note: tried a hash map first.
- DevPulse reads it from the code that is stored with each post, so nothing new is stored and
  the notes of posts that are refreshed or published later are found the same way.
- The note appears as a My note paragraph after the caption on the portfolio post, and as a
  My note line after the costs on LinkedIn. Several note lines are joined, and a note longer
  than 300 characters is cut at a word.
- The note is the owner's own words, so the rules about experience words apply to the caption
  only. HTML in a note is neutralised like the rest of the post, and LinkedIn text is escaped.

## Consequences

- The comment stays in the code, so it is also drawn on the card and the model sees it. The
  prompt already treats comments as data.
- Adding a note to a solution that was already posted changes its code, so it counts as a
  revised solution, which is not updated in place. Write the note when the solution is first
  pushed.
- Notes are not checked for quality. Only posts that need review are looked at by a person.
