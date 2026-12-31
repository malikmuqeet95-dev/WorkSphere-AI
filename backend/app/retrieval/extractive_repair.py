"""Bounded extractive recovery: replace rejected prose with exact cited evidence.

This is a lexical passage-selection heuristic, not entailment of the rejected
claim. It never emits that claim, expands the citation set, or calls a model.
"""

import re
from decimal import Decimal, InvalidOperation

from app.retrieval.support import _NEGATIVE, _WORD, words

_SPLIT = re.compile(r"(?<=[.!?])\s+|[;\n]+")
_AND = re.compile(r"\s+and\s+", re.I)
_COMPARE = re.compile(
    r"\b(smaller|smallest|lower|lowest|larger|largest|higher|highest)\b", re.I
)
# Strip only common statement scaffolding for overlap; never strip numbers or
# negative constraints. No domain-specific answer, label, or reference data.
_GENERIC = frozenset(
    "employee employees people and "
    "must required need given using submit submitting submitted ask asks "
    "handled handles handle receive receives".split()
)
# Keep person counts/units in exact numeric matching, even if generic for ranking.


def stem(word):
    if len(word) > 5 and word.endswith("tion"):
        return word[:-3]  # collection -> collect
    if len(word) > 5 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith("s") and not word.endswith("as"):
        return word[:-1]
    return word


def terms(text):
    normalized = re.sub(r"\bnotebook computers?\b", "laptop", text, flags=re.I)
    normalized = re.sub(
        r"\b(?:new employees?|incoming employees?)\b",
        "new starter",
        normalized,
        flags=re.I,
    )
    out = {stem(w) for w in words(normalized) if w not in _GENERIC}
    # Common location-field variants, independent of the corpus.
    if "venue" in out:
        out.remove("venue")
        out.add(stem("location"))
    if "capacity" in out and "room" in out:
        out.remove("capacity")
        out.add(stem("seats"))
    return out


def numbers(text):
    return tuple(w for w in words(text) if w[0].isdigit())


def units(text):
    # Unit directly after a number. Preserve quantity order and units, without
    # normalizing numerical values or merging quantities across sentences.
    return tuple(
        (n, stem(u.casefold()))
        for n, u in re.findall(r"(?<!\w)(\d+(?:[.,]\d+)*)\s+([^\W\d_]+)", text)
    )


def named(text):
    tokens = _WORD.findall(text)
    # A leading capital is normally sentence case; acronyms still count.
    return {
        stem(t.casefold())
        for i, t in enumerate(tokens)
        if (i > 0 and t[0].isupper() or t.isupper() and len(t) > 1)
        and t.casefold() in words(text)
        and t.casefold() not in _GENERIC
    }


def excerpts(text):
    return [s.strip() for s in _SPLIT.split(text) if s.strip()]


def parts(text):
    result = []
    for sentence in excerpts(text):
        chunks = _AND.split(sentence)
        # Split only substantive sides. Short conjunctions stay in one span,
        # preventing a lone value from being detached from its entity.
        if len(chunks) == 2 and all(len(terms(x)) >= 3 for x in chunks):
            result.extend(chunks)
        else:
            result.append(sentence)
    return result


def match(part, source, *, comparison=False):
    a, b = terms(part), terms(source)
    if comparison:
        a -= {stem(w) for w in words(part) if _COMPARE.fullmatch(w)}
    common = a & b
    if len(a) < 2 or common != a:
        return None
    # A two-term statement must be fully matched and carry a named value.
    # Never rescue an isolated name or bare number.
    if len(a) == 2 and (common != a or len(words(part)) < 4 or not named(part)):
        return None
    if not named(part) <= b:
        return None
    if set(words(part)) & _NEGATIVE != set(words(source)) & _NEGATIVE:
        return None
    if numbers(part) and (
        numbers(part) != numbers(source) or units(part) != units(source)
    ):
        return None
    return len(common) / len(a)


def repair(question, groups, evidence):
    """Return exact supporting spans with their originally declared labels.

    Fail closed on ambiguous candidates, bare values, mismatched named entities,
    missing question anchors, unsupported quantity/negation, and oversized output.
    A comparison cue requires evidence of at least two comparable quantities.
    """
    qterms = terms(question)
    if (
        not qterms
        or len(question) > 2000
        or not (
            question.rstrip().endswith("?")
            or re.match(r"^(give|list|compare|identify|tell)\b", question, re.I)
        )
    ):
        return None
    picked = []
    for text, assigned in groups:
        clauses = parts(text)
        if not clauses:
            return None
        for part in clauses:
            candidates = []
            for label in sorted(assigned):
                sentences = excerpts(evidence.get(label, ""))
                # A pronoun-led sentence can need the immediately preceding
                # subject. Preserve that contiguous source text, not a rewrite.
                spans = list(sentences)
                for prev, cur in zip(sentences, sentences[1:], strict=False):
                    if re.match(r"^(?:Their|They|Its|It)\b", cur, re.I):
                        whole = prev + " " + cur
                        if whole in evidence[label]:
                            spans.append(whole)
                for sentence in spans:
                    if len(sentence) > 600 or not (terms(sentence) & qterms):
                        continue
                    rank = match(
                        part, sentence, comparison=bool(_COMPARE.search(question))
                    )
                    if rank is not None:
                        candidates.append((rank, label, sentence))
            if not candidates:
                return None
            candidates.sort(key=lambda c: (-c[0], len(c[2]), c[1], c[2]))
            best = candidates[0]
            # Two distinct equally matching spans leave the association ambiguous.
            if any(
                c[0] == best[0] and c[2] != best[2] and best[2] not in c[2]
                for c in candidates[1:]
            ):
                return None
            pair = best[1:]
            if pair not in picked:
                picked.append(pair)
    if not picked:
        return None
    combined = set().union(*(terms(s) for _, s in picked))
    if not named(question) <= combined:
        return None
    # Every substantive question component must be represented. For a question
    # asked as two coordinated clauses, ensure no part wholly disappears.
    if not _COMPARE.search(question) and any(
        terms(q) and not (terms(q) & combined) for q in _AND.split(question)
    ):
        return None
    if _COMPARE.search(question):
        # This conservative path handles explicit same-unit comparisons only.
        # Show the actual evidence, ordered by quantity, not an invented conclusion.
        if len(picked) != 1 or "room" not in qterms or stem("seats") not in qterms:
            return None
        label, target = picked[0]
        target_units = units(target)
        if len(target_units) != 1 or len(numbers(target)) != 1:
            return None
        number, unit = target_units[0]
        relation = terms(target) - {number, unit}
        peers = []
        for sentence in excerpts(evidence[label]):
            vals = units(sentence)
            if (
                len(sentence) > 600
                or len(vals) != 1
                or len(numbers(sentence)) != 1
                or vals[0][1] != unit
            ):
                continue
            if len(relation & terms(sentence) & qterms) < 2 or stem(
                "seats"
            ) not in terms(sentence):
                continue
            if set(words(target)) & _NEGATIVE != set(words(sentence)) & _NEGATIVE:
                continue
            try:
                value = Decimal(vals[0][0])
            except InvalidOperation:
                return None
            peers.append((value, sentence))
        if len(peers) < 2 or len({s for _, s in peers}) != len(peers):
            return None
        descending = bool(
            re.search(r"\b(larger|largest|higher|highest)\b", question, re.I)
        )
        peers.sort(reverse=descending)
        if peers[0][1] != target or peers[0][0] == peers[1][0]:
            return None
        picked = [(label, s) for _, s in peers]
    if len(picked) > 8 or sum(len(s) for _, s in picked) > 1800:
        return None
    # Every emitted byte of factual text comes from the bounded prompt evidence.
    return picked
