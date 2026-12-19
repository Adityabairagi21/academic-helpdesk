class ConflictError(Exception):
    """The request is valid but the record's current state does not allow it."""


class ThrottledError(Exception):
    def __init__(self, retry_after):
        super().__init__("Too many attempts. Wait a few minutes and try again.")
        self.retry_after = retry_after
