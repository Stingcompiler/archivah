"""R5: no customer data in logs."""

import logging
import traceback


class SafeFormatter(logging.Formatter):
    """Log where an error happened and its type, never its message.

    Database errors quote the offending values, so the message may hold names,
    account numbers or amounts.
    """

    def formatException(self, exc_info):
        kind, _, tb = exc_info
        frames = "".join(f"  {f.filename}:{f.lineno} in {f.name}\n" for f in traceback.extract_tb(tb))
        return f"{frames}{kind.__name__} (message withheld)"
