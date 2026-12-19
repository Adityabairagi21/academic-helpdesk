import logging

from kombu.exceptions import OperationalError

logger = logging.getLogger(__name__)


def enqueue(task, *args):
    """Queue a task without letting a Redis outage break the page that asked for it."""
    try:
        task.apply_async(args=args, retry=False)
        return True
    except (OperationalError, OSError):
        logger.error("Could not queue task %s", task.name)
        return False
