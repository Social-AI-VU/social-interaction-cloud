"""
Remove what a speech model cannot say from a text.

Punctuation, capitals and accents stay as they are, because they change how a sentence sounds.
"""

import re

# The characters that Unicode calls emoji, except digits and punctuation such as the double exclamation mark
_EMOJI = (
    "\U0001F000-\U0001FAFF"
    "\u231A\u231B\u2328\u23CF\u23E9-\u23F3\u23F8-\u23FA\u25FB-\u25FE\u2600-\u2604\u260E\u2611\u2614\u2615\u2618\u261D"
    "\u2620\u2622\u2623\u2626\u262A\u262E\u262F\u2638-\u263A\u2640\u2642\u2648-\u2653\u265F\u2660\u2663\u2665\u2666\u2668"
    "\u267B\u267E\u267F\u2692-\u2697\u2699\u269B\u269C\u26A0\u26A1\u26A7\u26AA\u26AB\u26B0\u26B1\u26BD\u26BE\u26C4\u26C5"
    "\u26C8\u26CE\u26CF\u26D1\u26D3\u26D4\u26E9\u26EA\u26F0-\u26F5\u26F7-\u26FA\u26FD\u2702\u2705\u2708-\u270D\u270F\u2712"
    "\u2714\u2716\u271D\u2721\u2728\u2733\u2734\u2744\u2747\u274C\u274E\u2753-\u2755\u2757\u2763\u2764\u2795-\u2797\u27A1"
    "\u27B0\u27BF\u2B1B\u2B1C\u2B50\u2B55"
)
# These are normal text, such as (c) and arrows, unless the next character asks for an emoji
_TEXT_OR_EMOJI = (
    "\u00A9\u00AE\u2122\u2139\u2194-\u2199\u21A9\u21AA\u24C2\u25AA\u25AB\u25B6\u25C0\u2934\u2935\u2B05-\u2B07\u3030\u303D"
    "\u3297\u3299"
)
# An emoji can be followed by invisible characters that choose its look or join it to the next one
_EMOJI_PATTERN = (
    "(?:[" + _EMOJI + "]|[" + _TEXT_OR_EMOJI + "]\uFE0F)[\uFE0E\uFE0F\u200D\U000E0020-\U000E007F]*"
)
_TAG_PATTERN = r"<\|[^|<>]*\|>"

_KEYCAP = re.compile("([0-9#*])\uFE0F?\u20E3")
_LOOK = re.compile("[\uFE0E\uFE0F]")

_OPENING = "([{«“‘„¿¡"
_CLOSING = ".,!?;:…)]}»”’\"'"


def _make_remover(pattern):
    """Match everything that is next to each other at once, with the spaces around it."""
    return re.compile(r"\s*(?:{0})(?:\s*(?:{0}))*\s*".format(pattern))


_EMOJIS = _make_remover(_EMOJI_PATTERN)
_EMOJIS_AND_TAGS = _make_remover(_EMOJI_PATTERN + "|" + _TAG_PATTERN)


def clean_text(text, keep_tags):
    """
    Remove emojis from a text, and tags such as <|emotion:amusement|> if the model would read them aloud.

    :param text: The text to say
    :type text: str
    :param keep_tags: Whether the model understands tags
    :type keep_tags: bool
    :return: The text to send to the server. Can be empty.
    :rtype: str
    """
    text = _KEYCAP.sub(r"\1", text)
    text = (_EMOJIS if keep_tags else _EMOJIS_AND_TAGS).sub(_choose_space, text)
    return _LOOK.sub("", text)


def _choose_space(match):
    """Find what goes in the place of an emoji: a space between words, but nothing before a punctuation mark."""
    before, after = match.string[:match.start()], match.string[match.end():]
    if not before or not after or before[-1] in _OPENING:
        return ""

    removed = match.group()
    if not removed[-1].isspace():
        if after[0] in _CLOSING:
            return ""
        if not removed[0].isspace() and not after[0].isalnum():
            return ""
    return "\n" if "\n" in removed else " "
