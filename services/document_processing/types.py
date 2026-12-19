from dataclasses import dataclass, field


class DocumentError(Exception):
    """The file itself is the problem, so trying again cannot help. The text is shown to Admins."""


@dataclass(frozen=True)
class Block:
    """A heading, paragraph or table, in reading order."""

    text: str
    page: int | None = None
    heading: bool = False
    # Table rows, with the header row first. Empty for ordinary text.
    rows: tuple[str, ...] = ()


@dataclass
class Extracted:
    blocks: list[Block]
    page_count: int | None = None
    pages_without_text: list[int] = field(default_factory=list)

    @property
    def text(self):
        return "\n".join(block.text for block in self.blocks)


@dataclass(frozen=True)
class Chunk:
    text: str
    section: str
    page_start: int | None
    page_end: int | None
    token_count: int
