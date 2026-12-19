"""Checks an answer against the passages it cites.

This catches invented figures, dates and citations. It cannot prove that every sentence is a
faithful paraphrase.
"""

import re

UNITS = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen"
).split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
WORDS = {word: n for n, word in enumerate(UNITS)} | {
    word: 20 + 10 * n for n, word in enumerate(TENS)
}
WORDS |= {"hundred": 100, "thousand": 1000, "lakh": 100_000, "first": 1, "second": 2, "third": 3}
MONTHS = (
    "january february march april may june july august september october november december"
).split()
# "may" is also an ordinary word, so it only counts next to a number.
MONTH = re.compile(
    rf"\b(?:{'|'.join(m for m in MONTHS if m != 'may')}|may(?=\s+\d)|(?<=\d\s)may)\b"
)
DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
NUMBER = re.compile(r"\d+(?:,\d+)*(?:[.:]\d+)?")
TENS_UNIT = re.compile(rf"\b({'|'.join(TENS)})[ -]({'|'.join(UNITS[1:10])})\b")
# Each part keeps the space or line break after it. "Rs. 500" is not the end of a sentence.
SENTENCES = re.compile(r"(?<=[.!?।]\s)(?<!Rs\.\s)(?<!No\.\s)|(?<=\n)")
LIST_NUMBER = re.compile(r"(?m)^\s*\d+[.)]\s+")
MARKER = re.compile(r"\s*[\[(](?:passages?\s*)?\d+(?:\s*,\s*\d+)*[\])](?=[\s.,;]|$)", re.IGNORECASE)


def _plain(number):
    number = number.replace(",", "").replace(":", ".")
    whole, _, rest = number.partition(".")
    rest = rest.rstrip("0")
    return (whole.lstrip("0") or "0") + (f".{rest}" if rest else "")


def facts(text):
    """The numbers and months a text states. Number words count as numbers."""
    text = text.lower().translate(DIGITS)
    found = {_plain(number) for number in NUMBER.findall(text)}
    for tens, unit in TENS_UNIT.findall(text):
        found.add(str(WORDS[tens] + WORDS[unit]))
    found |= {str(WORDS[word]) for word in re.findall(r"[a-z]+", text) if word in WORDS}
    return found | set(MONTH.findall(text))


def stated(text):
    """What an answer must be able to prove. Small words such as "one" are left out."""
    text = text.lower().translate(DIGITS)
    found = {_plain(number) for number in NUMBER.findall(text)} | set(MONTH.findall(text))
    found |= {str(WORDS[tens] + WORDS[unit]) for tens, unit in TENS_UNIT.findall(text)}
    words = re.findall(r"[a-z]+", TENS_UNIT.sub("", text))
    return found | {str(WORDS[word]) for word in words if 10 <= WORDS.get(word, 0) < 100}


def tidy(text):
    """Remove citation marks, because sources are shown separately."""
    return MARKER.sub("", text).strip()


def check(answer, question, passages):
    """(text, citations, ""), or ("", [], problem) when the answer must not be shown."""
    count = len(passages)
    citations = list(dict.fromkeys(answer.citations))
    if not answer.reply.strip():
        return "", [], "The answer is empty."
    if not citations:
        return "", [], "No passage is cited."
    if any(not 1 <= number <= count for number in citations):
        return "", [], f"Citations must be numbers from 1 to {count}."
    text = tidy(answer.reply)
    cited = [passages[number - 1] for number in citations]
    proof = " \n ".join(
        " ; ".join((p.title, str(p.version), p.valid_from, p.section, p.pages, p.text))
        for p in cited
    )
    known = facts(proof) | facts(question)
    unproven = stated(LIST_NUMBER.sub("", text)) - known
    if unproven:
        text = _without_unproven(text, known)
    if not text:
        listed = ", ".join(sorted(unproven))
        return "", [], f"These are not in the cited passages: {listed}."
    return text, citations, ""


def _without_unproven(text, known):
    """Drop sentences with a figure that has no source, such as a total the model worked out."""
    kept = [part for part in SENTENCES.split(text) if not stated(LIST_NUMBER.sub("", part)) - known]
    rest = "".join(kept).strip()
    # What is left must still state a fact, or it is only an introduction.
    return rest if stated(rest) & known else ""
