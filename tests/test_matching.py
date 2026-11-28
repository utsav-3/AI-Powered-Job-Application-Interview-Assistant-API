from matching import match


def test_alias_match():
    r = match(["postgres", "python"], ["PostgreSQL", "Python", "Docker"])
    assert r.matched == ["PostgreSQL", "Python"]
    assert r.missing == ["Docker"]
    assert r.score == 66.67
    assert r.no_requirements is False


def test_java_does_not_match_javascript():
    r = match(["JavaScript"], ["Java"])
    assert r.matched == []
    assert r.missing == ["Java"]


def test_c_does_not_match_cpp():
    r = match(["C++"], ["C"])
    assert r.matched == []
    assert r.missing == ["C"]


def test_duplicates_collapsed():
    r = match([], ["Python", "python", "Py"])
    assert r.missing == ["Python"]


def test_preferred_overlap_removed():
    r = match(["gcp"], ["AWS"], ["aws", "GCP"])
    assert r.matched_preferred == ["GCP"]


def test_no_requirements():
    r = match(["Python"], [])
    assert r.score is None
    assert r.no_requirements is True


def test_zero_candidate_skills():
    assert match([], ["Python"]).score == 0.0
