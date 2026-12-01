"""Strip contact details from résumé text before it reaches an LLM.

Known limitations:
- Name parts shorter than 3 characters, and name parts that are skill words
  (known skills or tech words such as "Swift"), are only removed as part of
  the full name, never on their own.
- Bare personal domains (e.g. asha.dev) are kept; only http(s)://, www. and a
  fixed list of profile sites are redacted.
- Postal addresses are not removed.
- Phone numbers under 10 digits are only redacted on lines carrying a label
  such as Phone/Tel/Mobile/Contact.
"""
import re
from collections.abc import Iterable

from skill_normalizer import ALIASES, normalize_key

_KNOWN_SKILL_KEYS = set(ALIASES) | {normalize_key(v) for v in ALIASES.values()}

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_END = r"[^\s.,;:!?)\]'\"<>]"
_URL = re.compile(
    rf"(?:https?://[^\s<>\"']*{_END}"
    rf"|www\.[^\s<>\"']*{_END}"
    r"|(?<![\w.@/-])(?:linkedin\.com|github\.com|gitlab\.com|bitbucket\.org"
    r"|stackoverflow\.com|medium\.com|twitter\.com|x\.com|kaggle\.com|leetcode\.com)"
    rf"(?:/[^\s<>\"']*{_END})?)",
    re.IGNORECASE,
)
_PHONE = re.compile(r"(?<![\w.])(?:\+|\()?\d(?:[\s().-]*\d){9,14}(?!\d)")

# A name part must be a whole word; an apostrophe (straight or curly) also
# counts as a word character so "Kumar's" is not matched as "Kumar".
_WORD = "\\w'" + chr(0x2019)
_LEFT = f"(?<![{_WORD}])"
_RIGHT = f"(?![{_WORD}])"


_TECH_WORDS = {
    "rust", "go", "ruby", "julia", "swift", "dart", "elixir", "scala", "kotlin",
    "rails", "spring", "flask", "django", "react", "angular", "vue", "node",
    "java", "perl", "crystal",
}
_SKIP_WORDS = frozenset(_KNOWN_SKILL_KEYS | _TECH_WORDS)
_LABEL = re.compile(
    r"\b(?:phone|telephone|tel|mobile|mob|cell|contact|whatsapp|ph)\b", re.IGNORECASE
)
_LABELLED_DIGITS = re.compile(r"(?<!\w)[+(]?\d(?:[\s().\/-]*\d){5,}")
_NL = chr(10)
_YEAR_GROUP = re.compile(r"(?:19|20)\d\d")


def _phone_sub(m: re.Match) -> str:
    groups = re.findall(r"\d+", m.group(0))
    if all(len(g) == 4 and _YEAR_GROUP.fullmatch(g) for g in groups):
        return m.group(0)
    return "[PHONE]"


def _name_patterns(names: Iterable[str], protected: Iterable[str] = ()) -> list[re.Pattern]:
    skip = _SKIP_WORDS | {normalize_key(p) for p in protected}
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
    text = _NL.join(
        _LABELLED_DIGITS.sub("[PHONE]", ln) if _LABEL.search(ln) else ln
        for ln in text.split(_NL)
    )
    for pat in _name_patterns(names, protected):
        text = pat.sub("[NAME]", text)
    return text
