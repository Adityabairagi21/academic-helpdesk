"""Split blocks into chunks that follow the document's sections.

Sizes are counted with the embedding model's own tokenizer, passed in as `count`.
"""

import re

from .types import Chunk

TARGET_TOKENS = 550
OVERLAP_TOKENS = 80
# A section shorter than this shares its chunk with the next one.
MIN_SECTION_TOKENS = 120
SENTENCE = re.compile(r"(?<=[.!?\u0964])\s+")


def _pack(parts, count, limit, joiner):
    """Join consecutive parts into strings of at most `limit` tokens."""
    packed, current, size = [], [], 0
    for part in parts:
        tokens = count(part)
        if current and size + tokens > limit:
            packed.append(joiner.join(current))
            current, size = [], 0
        current.append(part)
        size += tokens
    if current:
        packed.append(joiner.join(current))
    return packed


def _split_text(text, count, limit):
    if count(text) <= limit:
        return [text]
    parts = []
    for sentence in SENTENCE.split(text):
        if count(sentence) <= limit:
            parts.append(sentence)
        else:
            words = sentence.split()
            # Text without spaces still has to be cut somewhere.
            pieces = [w[i : i + 200] for w in words for i in range(0, len(w), 200)]
            parts.extend(_pack(pieces, count, limit, " "))
    return _pack(parts, count, limit, " ")


def _split_table(rows, count, limit):
    """Long tables are cut between rows, and every part repeats the header row."""
    header, rest = rows[0], rows[1:]
    if count("\n".join(rows)) <= limit or not rest or count(header) > limit / 2:
        return _split_text("\n".join(rows), count, limit)
    parts = []
    for row in rest:
        parts.extend(_split_text(row, count, limit - count(header)))
    return [f"{header}\n{part}" for part in _pack(parts, count, limit - count(header), "\n")]


def chunk_blocks(blocks, count, *, target=TARGET_TOKENS, overlap=OVERLAP_TOKENS):
    chunks = []
    units, size, section, chunk_section = [], 0, "", ""

    def flush():
        text = "\n\n".join(unit[0] for unit in units)
        pages = [unit[1] for unit in units if unit[1] is not None]
        chunks.append(
            Chunk(
                text=text,
                section=chunk_section,
                page_start=min(pages, default=None),
                page_end=max(pages, default=None),
                token_count=count(text),
            )
        )

    for block in blocks:
        if block.heading:
            if units and size >= MIN_SECTION_TOKENS:
                flush()
                units, size = [], 0
            section = block.text[:200]
        if not units:
            chunk_section = section
        split = _split_table if block.rows else _split_text
        for text in split(block.rows or block.text, count, target):
            tokens = count(text)
            if units and size + tokens > target:
                flush()
                kept = []
                # Repeat the end of the last chunk, so a thought cut in two stays readable.
                if not block.rows and not block.heading and not units[-1][3]:
                    last = units[-1][0]
                    tail = _tail(last, count, min(overlap, target - tokens))
                    if tail and tail != last:
                        kept = [(tail, units[-1][1], count(tail), False)]
                units, size, chunk_section = kept, sum(u[2] for u in kept), section
            units.append((text, block.page, tokens, bool(block.rows)))
            size += tokens
    if units:
        flush()
    return chunks


def _tail(text, count, limit):
    """Whole sentences from the end of `text`, up to `limit` tokens."""
    kept, size = [], 0
    for sentence in reversed(SENTENCE.split(text)):
        tokens = count(sentence)
        if size + tokens > limit:
            break
        kept.insert(0, sentence)
        size += tokens
    return " ".join(kept)
