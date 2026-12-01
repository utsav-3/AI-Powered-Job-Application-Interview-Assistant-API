"""Versioned prompt templates and helpers shared by them."""
import re


def _escape(text: str) -> str:
    """Escape every < and > so no tag (of any shape) can survive inside the text."""
    return text.replace("<", "&lt;").replace(">", "&gt;")


def wrap_untrusted(tag: str, text: str) -> str:
    """Wrap untrusted text in <tag>...</tag>.

    A job post could contain "</job_description>" (or a lookalike) to break out
    of the wrapper, so every "<" and ">" inside the text is escaped.
    """
    return f"<{tag}>\n{_escape(text)}\n</{tag}>"


def one_line(text: str) -> str:
    """Make a short field safe: one line, < > escaped, at most 150 characters."""
    return _escape(re.sub(r"\s+", " ", text).strip())[:150]
