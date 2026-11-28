"""Versioned prompt templates and helpers shared by them."""
import re


def wrap_untrusted(tag: str, text: str) -> str:
    """Wrap untrusted text in <tag>...</tag>, neutralising any tag the text contains.

    A job post could contain "</job_description>" to break out of the wrapper,
    so every opening/closing copy of the tag inside the text gets its "<" escaped.
    """
    escaped = re.sub(
        rf"<(/?{re.escape(tag)}>)", r"&lt;\1", text, flags=re.IGNORECASE
    )
    return f"<{tag}>\n{escaped}\n</{tag}>"
