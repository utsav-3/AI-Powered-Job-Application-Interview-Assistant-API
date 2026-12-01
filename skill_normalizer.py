"""Turn skill names into comparable keys and display names (no I/O, no LLM)."""

NORMALIZER_VERSION = "1"

_EDGE_CHARS = " ,;:!?()[]{}\"'"

# alias key -> display name. Each display name's own key is added below.
ALIASES: dict[str, str] = {}
_GROUPS = {
    "PostgreSQL": ["postgres", "postgresql", "psql"],
    "JavaScript": ["js", "javascript"],
    "TypeScript": ["ts", "typescript"],
    "Kubernetes": ["k8s", "kubernetes"],
    "Python": ["py", "python", "python3"],
    "Node.js": ["node", "nodejs", "node.js"],
    "React": ["react", "reactjs", "react.js"],
    "Machine Learning": ["ml", "machine learning"],
    "NLP": ["nlp", "natural language processing"],
    "LLMs": ["llm", "llms", "large language models"],
    "REST APIs": ["rest", "rest api", "rest apis", "restful api", "restful apis"],
    "GCP": ["gcp", "google cloud", "google cloud platform"],
    "AWS": ["aws", "amazon web services"],
    "SQL": ["sql"],
    "Docker": ["docker"],
    "Git": ["git"],
    "FastAPI": ["fastapi"],
    "CI/CD": ["ci/cd", "cicd", "ci cd"],
    "scikit-learn": ["sklearn", "scikit-learn", "scikit learn"],
    "PyTorch": ["pytorch"],
    "TensorFlow": ["tensorflow"],
    "RAG": ["rag", "retrieval augmented generation", "retrieval-augmented generation"],
}


def skill_key(name: str) -> str:
    """Lowercase, collapse spaces, and trim edge punctuation (keeps + # . / - inside)."""
    key = " ".join(name.casefold().split())
    key = key.strip(_EDGE_CHARS).rstrip(".")
    return key.strip(_EDGE_CHARS)


for _display, _keys in _GROUPS.items():
    for _k in [*_keys, _display]:
        ALIASES[skill_key(_k)] = _display


_VARIANTS: dict[str, set[str]] = {}
for _k, _d in ALIASES.items():
    _VARIANTS.setdefault(_d, set()).add(_k)


def variant_keys(name: str) -> set[str]:
    """All keys that mean the same skill as name (its own key plus known aliases)."""
    return set(_VARIANTS.get(canonical(name), set())) | {skill_key(name)}


def canonical(name: str) -> str:
    """Display name: the alias target if known, else the input with spaces tidied."""
    tidy = " ".join(name.split())
    return ALIASES.get(skill_key(name), tidy)


def normalize_key(name: str) -> str:
    """Key used for matching: same for every alias of one skill."""
    return skill_key(canonical(name))
