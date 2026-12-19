"""Queries about danger to a person are always urgent, whatever the model says.

This is a list of words, so it raises some harmless queries too. That is the safer mistake.
"""

import re

DANGER = re.compile(
    r"\bragg(?:ing|ed)\b|\bsuicid|\bkill(?:ing)? (?:my|him|her|them)sel|\bend my life\b"
    r"|\bself[- ]harm|\bthreat(?:en(?:ed|ing|s)?|s)\b|\bassault|\bharass|\bmolest|\brap(?:e|ed)\b"
    r"|\bstalk(?:ing|ed|er)\b|\bbeat(?:en|ing)? (?:me|him|her|us|up)\b|\bblackmail"
    r"|\b(?:marna|maarna|maar|jaan se|khudkushi|dhamki|chhedkhani|ched ?khani)\b"
    r"|रैगिंग|आत्महत्या|धमकी|छेड़छाड़|मारपीट|जान से",
    re.IGNORECASE,
)


def in_danger(text):
    return DANGER.search(text) is not None
