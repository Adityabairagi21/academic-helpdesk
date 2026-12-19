"""Finds Hindi written in Latin letters, which the reranker cannot match to English text."""

import re

# Common words that are not also English words.
WORDS = set(
    "kya kab kaise kaisa kaisi kitna kitni kitne kahan kaun kyun kyon hai hain hota hoti hote "
    "hoga hogi honge tha thi chahiye karna karne karu karun karein milta milti milega milegi "
    "lagta lagti lagega lagegi mein mera meri mere mujhe liye nahi nahin batao bataiye sakta "
    "sakti sakte wala wali agar gaya gayi raha rahi rahe abhi aur ki ka ke ko se tak".split()
)


def is_romanised_hindi(text):
    found = [word for word in re.findall(r"[a-z]+", text.lower()) if word in WORDS]
    return len(found) >= 2
