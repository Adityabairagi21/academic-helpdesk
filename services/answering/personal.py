"""Requests for one person's own records, which the assistant has no access to."""

import re

RECORD = (
    r"(?:marks?|grades?|results?|cgpa|sgpa|gpa|percentage|attendance|dues?|balance|backlogs?|"
    r"fee status|fees? (?:due|paid|pending|status|balance)|transcript|score|rank|"
    r"admit card|hall ticket|application status|query status|scholarship status)"
)
SHOW = r"(?:show|tell|give|send|check|view|see|get|find|know|display)"
ASK = r"(?:what(?:'s| is| are| was| were)?|how (?:much|many))"
HINDI_ASK = r"(?:kitn[aei]|kya|batao|bata|dikhao|dikha|check)"
PATTERNS = [
    rf"\b{SHOW}\b.{{0,25}}\bmy\b.{{0,25}}\b{RECORD}\b",
    rf"\b{ASK}\b.{{0,12}}\bmy\b.{{0,25}}\b{RECORD}\b",
    rf"\bhow (?:much|many)\b.{{0,15}}\b{RECORD}\b.{{0,15}}\b(?:do i have|i have|have i got)\b",
    r"\bhow much\b.{0,20}\b(?:do i owe|i owe|have i paid)\b",
    r"\b(?:did|have) i (?:pass|passed|fail|failed|clear|cleared)\b",
    r"\bam i (?:short|behind|failing|passing|detained)\b",
    rf"^\s*my\b.{{0,25}}\b{RECORD}\b\W*$",
    # Hinglish: "meri attendance kitni hai", "mere marks batao".
    rf"\b(?:meri|mera|mere|mujhe apn[aei])\b.{{0,25}}\b{RECORD}\b.{{0,20}}\b{HINDI_ASK}\b",
    # Someone else's records.
    rf"\b{RECORD}\b.{{0,12}}\bof\b.{{0,25}}\b(?:roll|student|enrol\w*)\b.{{0,15}}\d",
    rf"\broll\b.{{0,15}}\d.{{0,25}}\b{RECORD}\b",
    r"मेर[ीेा].{0,25}(?:उपस्थिति|अंक|परिणाम|बकाया|फीस).{0,20}(?:कितन|क्या|बता|दिखा)",
]
# Questions about the rules stay questions about the rules.
RULE = re.compile(
    r"\b(?:rule|policy|procedure|process|how (?:can|do|should|to)|minimum|required|"
    r"criteria|if my|when (?:will|are|is)|where (?:can|do))\b",
    re.IGNORECASE,
)
PERSONAL = re.compile("|".join(PATTERNS), re.IGNORECASE)


def asks_for_personal_record(text):
    text = " ".join(text.split())
    return bool(PERSONAL.search(text)) and not RULE.search(text)
