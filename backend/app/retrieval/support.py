"""Conservative lexical support gate on bounded, actually supplied evidence.

Not an entailment model: paraphrases, inference and ambiguous wording may abstain.
No provider, retrieval, or additional evidence is consulted.
"""

import re
import unicodedata

_STOP = frozenset(
    """
    a an the of to for in on at by from with as is are was were be been being
    has have had do does did will would can could should may might shall
    it its this that these those they their them he she his her we our you your
    what which who when where how why than then there here please
    question answer source sources day weekday according stated states
    says said specifies specified indicates noted mentions shown
    """.split()
)
_NEGATIVE = frozenset(
    "no not never without neither nor except prohibited forbidden cannot".split()
)
_WORD = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]+(?:[-'][^\W\d_]+)*", re.UNICODE)
_BREAK = re.compile(r"[.!?](?=\s|$)|[;\n]+|,(?!\d)")
_CLAUSE = re.compile(r"\s+and\s+", re.I)
_CONFIRMATION = re.compile(
    r"^confirmed by (?:the )?(?:policy|document|source|evidence)$", re.I
)


def words(text):
    normalized = unicodedata.normalize("NFKC", text).replace("’", "'")
    normalized = re.sub(r"\b([a-z]+)n't\b", r"\1 not", normalized, flags=re.I)
    normalized = re.sub(
        r"\bit(?=\s+(?:service\s+)?desk\b)", "IT", normalized, flags=re.I
    )
    # Preserve the uppercase department acronym IT, which would otherwise
    # disappear as the pronoun "it" and permit an incorrect desk attribution.
    return tuple(
        item.casefold()
        for item in _WORD.findall(normalized)
        if item.casefold() not in _STOP or item == "IT"
    )


def windows(text):
    """Sentence/line windows; include short nonnumeric preceding headings.

    Never concatenate adjacent numeric table rows to fabricate an association.
    """
    lines = [s.strip() for s in re.split(r"\n+|(?<=[.!?])\s+", text) if s.strip()]
    previous = ""
    for line in lines:
        current = words(line)
        if current:
            yield current
            if (
                previous
                and len(words(previous)) <= 8
                and not re.search(r"\d|[.!?;|]", previous)
            ):
                yield (*words(previous), *current)
        previous = line


def ordered_subset(need, haystack):
    seq = iter(haystack)
    return all(any(value == word for value in seq) for word in need)


def anchor_variants(word):
    # Allow only common inflection differences for question anchors (not claims).
    values = {word}
    if len(word) > 4 and word.endswith(("s", "d")):
        values.add(word[:-1])
    if len(word) > 5 and word.endswith("ed"):
        values.add(word[:-2])
    return values


def relevant(scope, candidate):
    actual = set().union(*(anchor_variants(w) for w in candidate))
    return all(anchor_variants(w) & actual for w in scope)


def supported(claim, evidence, scope=()):
    if not claim:
        return False
    numeric = {w for w in claim if w[0].isdigit()}
    for candidate in windows(evidence):
        # For a bare value, do not bind it to a row/window containing other
        # quantities. The field association would be ambiguous.
        if (
            numeric
            and len(claim) <= 3
            and numeric != {w for w in candidate if w[0].isdigit()}
        ):
            continue
        if (
            relevant(scope, candidate)
            and set(claim) & _NEGATIVE == set(candidate) & _NEGATIVE
            and ordered_subset(claim, candidate)
        ):
            return True
    # Strict one-amount pipe-separated rows allow a different field ordering
    # in the answer, while retaining the entity and field in the same row.
    if numeric:
        for line in evidence.splitlines():
            if "|" not in line:
                continue
            row = words(line)
            if (
                numeric == {w for w in row if w[0].isdigit()}
                and set(claim) <= set(row)
                and relevant(scope, row)
                and set(claim) & _NEGATIVE == set(row) & _NEGATIVE
            ):
                return True
    return False


def claims(text):
    out = []
    for part in _BREAK.split(text):
        part = part.strip(" \t\r.,:;!?–—-")
        if not part:
            continue
        parts = _CLAUSE.split(part)
        if len(parts) == 2 and all(words(p) for p in parts):
            a, b = (words(p) for p in parts)
            if (len(a) <= 2 and len(b) <= 2) or (
                any(x[0].isdigit() for x in a) and any(x[0].isdigit() for x in b)
            ):
                out.extend(parts)
                continue
        out.append(part)
    return out


def question_scope(question, parts):
    """Anchor short answers to the question; keep ordered two-part queries."""
    if not question.rstrip().endswith("?"):
        # Short search-style questions (e.g. "Paris allowance") carry scope.
        anchors = words(question)
        if (
            len(parts) == 1
            and len(words(parts[0])) <= 3
            and 0 < len(anchors) <= 5
            and not re.search(
                r"\b(?:summarize|report|compare|generate|write)\b", question, re.I
            )
        ):
            return [anchors]
        return [()] * len(parts)
    if len(parts) == 1 and len(words(parts[0])) <= 3:
        return [words(question)]
    # In a complete sentence, retain explicit named entities from the question;
    # do not require exact lexical overlap of every relational verb. The first
    # word of the question is normally sentence-capitalized, not a named entity.
    entities = tuple(
        token.casefold()
        for token in _WORD.findall(question)[1:]
        if token[0].isupper() and token.casefold() not in _STOP
    )
    if len(parts) == 1:
        return [entities]
    queries = _CLAUSE.split(question)
    if len(queries) == len(parts) and all(len(words(p)) <= 2 for p in parts):
        return [words(q) for q in queries]
    return [()] * len(parts)


def support_groups(question, groups, evidence):
    """Return supported labels per citation group, or None to abstain.

    Each clause must match at least one of its own declared sources; retain a
    label only when it supports a clause. Never invent or move a label.
    """
    result = []
    previous = None
    for text, assigned in groups:
        base = text.strip(" \t\r.,:;!?–—-")
        if previous and _CONFIRMATION.fullmatch(base):
            parts = [previous]
        else:
            parts = claims(text)
        if not parts:
            return None
        accepted = set()
        for part, scope in zip(parts, question_scope(question, parts), strict=True):
            matched = {
                label
                for label in assigned
                if label in evidence and supported(words(part), evidence[label], scope)
            }
            if not matched:
                return None
            accepted.update(matched)
            previous = part
        result.append(accepted)
    return result
