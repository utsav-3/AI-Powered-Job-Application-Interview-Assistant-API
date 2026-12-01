"""Strip contact details from résumé text before it reaches an LLM.

Known limitations:
- Name parts shorter than 3 characters are only removed as part of the full
  name, never on their own.
- Name parts that are skill words ARE redacted on their own unless the caller
  lists them in `protected` (the upload route passes only the user's OWN
  skills as `protected`, not the whole skills table).
- Bare personal domains (e.g. asha.dev) are kept; only http(s)://, www. and a
  fixed list of profile sites are redacted.
- Postal addresses are not removed.
- Phone numbers under 10 digits are only redacted when they directly follow a
  label such as Phone/Tel/Mobile/Contact.
"""
import re
from collections.abc import Iterable

from skill_normalizer import normalize_key

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_END = r"[^\s.,;:!?)\]'\"<>]"
_URL = re.compile(
    rf"(?:https?://[^\s<>\"']*{_END}"
    rf"|www\.[^\s<>\"']*{_END}"
    r"|(?<![\w@/-])(?:[\w-]+\.)*(?:linkedin\.com|github\.com|gitlab\.com|bitbucket\.org"
    r"|stackoverflow\.com|medium\.com|twitter\.com|x\.com|kaggle\.com|leetcode\.com"
    r"|github\.io|gitlab\.io|vercel\.app|netlify\.app)"
    rf"(?:/[^\s<>\"']*{_END})?)",
    re.IGNORECASE,
)
_PHONE = re.compile(r"(?<![\w.])(?:\+|\()?\d(?:[ \t().-]*\d){9,17}(?!\d)")

# A name part must be a whole word; an apostrophe (straight or curly) before
# the left edge counts as a word character so "O'Kumar" does not match.
_WORD = "\\w'" + chr(0x2019)
_LEFT = f"(?<![{_WORD}])"
# ...except a possessive "'s" / "’s", which still ends the name.
_RIGHT = r"(?!\w)(?!['" + chr(0x2019) + r"](?!s(?!\w)))"

_YEAR_GROUP = re.compile(r"(?:19|20)\d\d")

# A number directly after a label: Phone: 555-1234 567 / 98765 43210
_NUM = r"[+(]?\d(?:[ \t().\/-]*\d){5,}"
_LABELLED = re.compile(
    r"\b(?:phone|tel|telephone|mobile|mob|cell|contact|whatsapp|ph)\b(?!\.?\s*d\b)"
    r"(?:\s*(?:no\.?|number|#))?\s*[:.\-]?\s*"
    rf"((?:{_NUM}|\[PHONE\])(?:\s*[/,]\s*(?:{_NUM}|\[PHONE\]))*)",
    re.IGNORECASE,
)


def _is_year_run(s: str) -> bool:
    if "+" in s or "(" in s:
        return False
    groups = re.findall(r"\d+", s)
    if not groups:
        return False
    years = [bool(_YEAR_GROUP.fullmatch(g)) for g in groups]
    if all(years):
        return True  # only years: never a phone, whatever the count
    # month.year / year.month pairs such as 01.2019 - 12.2021
    return any(years) and all(
        y or (len(g) == 2 and 1 <= int(g) <= 12) for g, y in zip(groups, years)
    )


def _phone_sub(m: re.Match) -> str:
    return m.group(0) if _is_year_run(m.group(0)) else "[PHONE]"


def _labelled_sub(m: re.Match) -> str:
    number = m.group(1)
    if _is_year_run(number):
        return m.group(0)
    return m.group(0)[: m.start(1) - m.start(0)] + "[PHONE]"


def _name_patterns(names: Iterable[str], protected: Iterable[str] = ()) -> list[re.Pattern]:
    skip = {normalize_key(p) for p in protected}
    full, parts = [], []
    for name in names:
        tokens = name.split()
        if not tokens:
            continue
        full.append(r"\s+".join(re.escape(t) for t in tokens))
        for t in tokens:
            if len(t) >= 3 and normalize_key(t) not in skip:
                parts.append(re.escape(t))
    pats = []
    for group in (sorted(full, key=len, reverse=True), parts):
        if group:
            pats.append(
                re.compile(_LEFT + "(?:" + "|".join(group) + ")" + _RIGHT, re.IGNORECASE)
            )
    return pats


def redact_contact_info(
    text: str, names: Iterable[str] = (), protected: Iterable[str] = ()
) -> str:
    text = _EMAIL.sub("[EMAIL]", text)
    text = _URL.sub("[URL]", text)
    text = _PHONE.sub(_phone_sub, text)
    text = _LABELLED.sub(_labelled_sub, text)
    for pat in _name_patterns(names, protected):
        text = pat.sub("[NAME]", text)
    return text
