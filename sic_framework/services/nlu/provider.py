"""
What all providers of the NLU service share.
"""


class NLUError(Exception):
    """There is no result. The text is for the application and the log, so never put what the person said in it."""


def check_request(request):
    """
    Check the intents and entities of a request.

    :param request: The request
    :type request: NLURequest
    :raises NLUError: If they cannot be used
    """
    if not request.intents and not request.entities:
        raise NLUError("The request has no intents and no entities")

    for name, examples in _items(request.intents, "intents"):
        if examples is not None and not _is_list_of_texts(examples):
            raise NLUError("The examples of intent {!r} must be a list of texts".format(name))
    for name, wanted in _items(request.entities, "entities"):
        if not isinstance(wanted, str) and not (wanted and _is_list_of_texts(wanted)):
            raise NLUError("Entity {!r} needs a description, or a list of allowed values".format(name))


def _items(names, field):
    if names is None:
        return ()
    if not isinstance(names, dict) or not all(isinstance(name, str) and name.strip() for name in names):
        raise NLUError("{} must be a dict with names".format(field))
    return names.items()


def _is_list_of_texts(values):
    return isinstance(values, (list, tuple)) and all(isinstance(value, str) for value in values)
