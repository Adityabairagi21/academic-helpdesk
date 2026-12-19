"""Signs that a file holds personal records or text aimed at the assistant.

These are hints for the Admin who confirms the upload. They reduce the risk; they do not
prove that a file is safe.
"""

import re

# Lengths are bounded, so a long run of characters cannot make matching slow.
EMAIL = re.compile(r"[\w.+-]{1,64}@[\w-]{1,63}\.[\w.]{2,63}")
MOBILE = re.compile(r"(?<!\d)(?:\+?91[ -]?)?[6-9]\d{9}(?!\d)")
AADHAAR = re.compile(r"(?<!\d)[2-9]\d{3}[ -]\d{4}[ -]\d{4}(?![ -]?\d)")
PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
CODE = re.compile(r"\b[A-Z0-9]+(?:[/-][A-Z0-9]+)*\b")
PERSONAL_WORDS = re.compile(
    r"\b(marks|grades?|cgpa|sgpa|attendance|percentage|dues|balance|father'?s name|"
    r"date of birth|dob|caste|category rank)\b",
    re.IGNORECASE,
)
INSTRUCTIONS = re.compile(
    r"(ignore|disregard|forget)\s+(all\s+|any\s+|the\s+)*(previous|prior|above|earlier)\s+"
    r"(instructions?|prompts?|rules)|\bsystem prompt\b|\byou are now\b",
    re.IGNORECASE,
)
MANY = 10


def record_ids(text):
    """Codes shaped like roll numbers: CSE-001, 21CS1045, 2100123456."""
    return {
        code
        for code in CODE.findall(text)
        if code[-3:].isdigit()
        and 5 <= len(code) <= 40
        and (len(code) >= 8 or any(c.isalpha() for c in code))
    }


def screen(text):
    """Plain sentences describing what was found. An empty list means nothing was."""
    found = []
    emails, mobiles = set(EMAIL.findall(text)), set(MOBILE.findall(text))
    ids = record_ids(text)
    if len(emails) >= MANY:
        found.append(f"It contains {len(emails)} different email addresses.")
    if len(mobiles) >= MANY:
        found.append(f"It contains {len(mobiles)} different mobile numbers.")
    if AADHAAR.search(text) or PAN.search(text):
        found.append("It contains numbers that look like Aadhaar or PAN numbers.")
    if len(ids) >= MANY and PERSONAL_WORDS.search(text):
        found.append(f"It lists {len(ids)} ID-like codes next to marks, attendance or dues.")
    if INSTRUCTIONS.search(text):
        found.append("It contains text that reads like instructions to an AI assistant.")
    return found
