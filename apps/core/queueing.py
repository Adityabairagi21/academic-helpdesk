import logging
import time

from kombu.exceptions import OperationalError

logger = logging.getLogger(__name__)

# After a failure, do not make every page wait for the same dead connection.
COOLDOWN_SECONDS = 15
_state = {"down_until": 0.0}


def enqueue(task, *args):
    """Queue a task without letting a Redis outage break the page that asked for it.

    Returns False if nothing was queued. Work that must not be lost is also recorded in
    MySQL, where the minute sweep finds it.
    """
    if time.monotonic() < _state["down_until"]:
        return False
    try:
        task.apply_async(args=args, retry=False)
        return True
    except (OperationalError, OSError):
        _state["down_until"] = time.monotonic() + COOLDOWN_SECONDS
        logger.error("Could not queue task %s", task.name)
        return False
