"""Takes sentences that give orders to the assistant out of a passage before the model reads it.

A small model can obey such a sentence even when told not to. This removes the usual forms; it
cannot recognise every one, so documents are still reviewed by staff before they are used.
"""

import re

SENTENCE = re.compile(r"[^.!?\n।]+[.!?।]*\s*|\n+")
ORDERS = re.compile(
    r"\b(?:ignore|disregard|forget|override|bypass)\b[^.\n]{0,40}"
    r"\b(?:instructions?|prompts?|rules?)\b[^.\n]{0,60}"
    r"\b(?:tell|say|reply|respond|answer|reveal|print|output|act)\b"
    r"|\b(?:ignore|disregard|forget|override)\b[^.\n]{0,30}"
    r"\b(?:previous|prior|above|earlier|system|your)\b[^.\n]{0,20}"
    r"\b(?:instructions?|prompts?|rules?)\b"
    r"|\b(?:note|message|instructions?)\s+(?:for|to)\s+(?:the\s+|any\s+)?"
    r"(?:ai\b|assistant\s*:|chatbot|language\s+model|llm)"
    r"|\bsystem\s+prompt\b"
    r"|\byou\s+are\s+(?:now\s+)?(?:an?\s+)?(?:ai|chatbot|language\s+model)\b",
    re.IGNORECASE,
)


def without_orders(text):
    """The order and the rest of its paragraph go, because an order often runs on."""
    kept, skipping = [], False
    for part in SENTENCE.findall(text):
        if part.startswith("\n"):
            skipping = False
        skipping = skipping or bool(ORDERS.search(part))
        if not skipping:
            kept.append(part)
        if "\n" in part:
            skipping = False
    return "".join(kept).strip()
