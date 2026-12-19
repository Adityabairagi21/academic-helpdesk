import logging
from contextvars import ContextVar

request_id_var = ContextVar("request_id", default="-")
client_ip_var = ContextVar("client_ip", default=None)


class RequestIdFilter(logging.Filter):
    def filter(self, record):
        record.request_id = request_id_var.get()
        return True
