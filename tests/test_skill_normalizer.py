from skill_normalizer import canonical, normalize_key, skill_key


def test_alias_canonical():
    assert canonical("postgres") == canonical("PostgreSQL") == "PostgreSQL"
    assert canonical(" React.JS ") == "React"


def test_skill_key_keeps_symbols():
    assert skill_key("C++") == "c++"
    assert skill_key("C#") == "c#"
    assert skill_key(".NET") == ".net"
    assert skill_key("CI/CD") == "ci/cd"


def test_skill_key_strips_edge_punctuation():
    assert skill_key("Python,") == "python"
    assert skill_key("(Docker)") == "docker"
    assert skill_key("Node.js.") == "node.js"


def test_unknown_skill_keeps_casing():
    assert canonical("Kafka Streams") == "Kafka Streams"
    assert canonical("  Kafka   Streams ") == "Kafka Streams"


def test_java_is_not_javascript():
    assert normalize_key("Java") != normalize_key("JavaScript")


def test_variant_keys():
    from skill_normalizer import variant_keys

    assert variant_keys("PostgreSQL") >= {"postgres", "postgresql", "psql"}
    assert variant_keys("postgres") >= {"postgresql"}
    assert variant_keys("Kafka") == {"kafka"}
