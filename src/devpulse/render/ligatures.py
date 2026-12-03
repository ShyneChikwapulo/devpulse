from collections.abc import Sequence

from devpulse.render.highlight import HighlightError, Token

NO_LIGATURE_SEQUENCES: tuple[str, ...] = ("/=",)


def break_ligatures(
    lines: Sequence[Sequence[Token]], sequences: Sequence[str] = NO_LIGATURE_SEQUENCES
) -> tuple[tuple[Token, ...], ...]:
    """Mark sequences whose ligature would change how the code reads.

    Fira Code draws /= like a not-equal sign, but in most languages it means divide-assign.
    The text is never changed. The marked characters are only flagged so the card can draw them
    without a ligature. Adjacent characters of the same kind and flag are merged into one token.
    """
    result: list[tuple[Token, ...]] = []
    for line in lines:
        text = "".join(token.text for token in line)
        kinds = [token.kind for token in line for _ in token.text]
        marked = [False] * len(text)
        for sequence in sequences:
            start = text.find(sequence)
            while start != -1:
                for index in range(start, start + len(sequence)):
                    marked[index] = True
                start = text.find(sequence, start + 1)
        grouped: list[Token] = []
        for index, character in enumerate(text):
            ligatures = not marked[index]
            if grouped and grouped[-1].kind == kinds[index] and grouped[-1].ligatures == ligatures:
                last = grouped[-1]
                grouped[-1] = Token(last.kind, last.text + character, ligatures)
            else:
                grouped.append(Token(kinds[index], character, ligatures))
        if "".join(token.text for token in grouped) != text:
            raise HighlightError("breaking ligatures changed the code")
        result.append(tuple(grouped))
    return tuple(result)
