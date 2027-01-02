"""
How long a service may work on a request.
"""

import time


def get_deadline(component, request):
    """
    Find the moment at which the application stops waiting for the reply.

    The time that the request waited behind another one counts too. Both timestamps come from Redis, so the clocks of
    the two machines do not have to be equal.

    :param component: The component that handles the request
    :type component: SICComponent
    :param request: The request
    :type request: SICRequest
    :return: A value of time.monotonic(), or None if there is no limit
    :rtype: float
    """
    timeout = getattr(request, "_timeout", None)
    if timeout is None:
        return None
    now, sent = component._get_timestamp(), request._timestamp  # tuples of (seconds, microseconds)
    waited = now[0] - sent[0] + (now[1] - sent[1]) / 1e6
    return time.monotonic() + timeout - waited
