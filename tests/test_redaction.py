import pytest

from redaction import redact_contact_info as r


def test_email():
    assert r("mail asha.k@mail.co.in now") == "mail [EMAIL] now"


@pytest.mark.parametrize("p", ["+91 98765 43210", "(555) 123-4567", "555.123.4567"])
def test_phone(p):
    assert r(f"call {p} today") == "call [PHONE] today"


@pytest.mark.parametrize(
    "u",
    [
        "https://github.com/asha",
        "http://asha.dev/blog",
        "www.asha.dev",
        "linkedin.com/in/asha",
        "github.com/asha",
        "gitlab.com/asha",
        "bitbucket.org/asha",
        "stackoverflow.com/users/1",
        "medium.com/@asha",
        "twitter.com/asha",
        "x.com/asha",
        "kaggle.com/asha",
        "leetcode.com/asha",
    ],
)
def test_urls(u):
    assert r(f"see {u} ok") == "see [URL] ok"


def test_tech_terms_untouched():
    t = "ASP.NET, Socket.IO, Next.js, Vue.js, Node.js, React.js, Express.js, D3.js, .NET 8, scikit-learn, C++, C#, CI/CD"
    assert r(t) == t


def test_other_bare_domain_kept():
    assert r("site asha.dev") == "site asha.dev"


@pytest.mark.parametrize("t", ["2019-2023", "GPA 8.7", "Python 3.12", "2019 - 2023"])
def test_years_untouched(t):
    assert r(t) == t


def test_full_name_flexible():
    assert r("ASHA   kumar wrote", names=["Asha Kumar"]) == "[NAME] wrote"


def test_name_parts_whole_word():
    out = r("Asha built it. Kumar too. Ashanti Kumaraswamy Kumar's", names=["Asha Kumar"])
    assert out == "[NAME] built it. [NAME] too. Ashanti Kumaraswamy [NAME]'s"


def test_skill_name_part_skipped():
    out = r("I know Python and Docker.", names=["Python Docker"], protected=["Python", "Docker"])
    assert out == "I know Python and Docker."


def test_short_parts_ignored():
    assert r("Al is Bo", names=["Al Bo"]) == "Al is Bo"


def test_regex_chars_escaped():
    assert r("x a+b y", names=["a+b"]) == "x [NAME] y"


def test_skill_word_name_parts_redacted_by_default():
    out = r("Rust Go dev knows Rust and Go.", names=["Rust Go"])
    assert out == "[NAME] dev knows [NAME] and Go."  # "Go" is < 3 chars


def test_skill_word_name_parts_kept_when_protected():
    out = r("Rust Go dev knows Rust and Go.", names=["Rust Go"], protected=["Rust", "Go"])
    assert out == "[NAME] dev knows Rust and Go."


def test_protected_terms_kept():
    out = r("Asha built Kafka pipelines", names=["Asha Kafka"], protected=["Kafka"])
    assert out == "[NAME] built Kafka pipelines"


def test_year_runs_not_phone():
    assert r("2019 2020 2021") == "2019 2020 2021"
    assert r("+91 98765 43210") == "[PHONE]"


def test_labelled_short_phones():
    assert r("Phone: 555-1234 567") == "Phone: [PHONE]"
    assert r("Mobile - 2345678") == "Mobile - [PHONE]"
    assert r("Tel. 22 2345 6789") == "Tel. [PHONE]"


def test_unlabelled_digits_unchanged():
    t = "Python 3.12, scored 8765432 points"
    assert r(t) == t


def test_contact_label_with_email():
    assert r("Contact: asha@x.com") == "Contact: [EMAIL]"


def test_short_parts_kept_skill_parts_redacted():
    out = r("Li Swift ... Swift UI ... Li", names=["Li Swift"])
    assert out == "[NAME] ... [NAME] UI ... Li"


def test_year_exemption_strict():
    assert r("2019 2020 2021") == "2019 2020 2021"
    assert r("+2019 2020 2021") == "[PHONE]"
    assert r("(2019) 2020 2021") == "[PHONE]"
    # A run made only of year groups is never a phone, regardless of count.
    assert r("2019 2020 2021 2022") == "2019 2020 2021 2022"


@pytest.mark.parametrize(
    "t",
    [
        "Ph.D. 2015-2019",
        "Contact: 2018-2022",
        "Contact centre handling 1500000 calls",
        "Mobile apps: 100000 users",
        "Worked at cell 2020 2021 2022 team",
    ],
)
def test_label_rule_does_not_over_redact(t):
    assert r(t) == t


def test_label_two_numbers():
    assert r("Phone: 555-1234 567 / 98765 43210") == "Phone: [PHONE]"


@pytest.mark.parametrize(
    "u",
    [
        "in.linkedin.com/in/asharao",
        "asharao.github.io",
        "asharao.github.io/portfolio",
        "my-app.vercel.app",
        "asha.gitlab.io",
        "asha.netlify.app",
    ],
)
def test_profile_urls_with_subdomains(u):
    assert r(f"see {u} now") == "see [URL] now"


def test_bare_personal_domain_kept():
    assert r("see asha.dev now") == "see asha.dev now"


@pytest.mark.parametrize(
    "t",
    [
        "2021 - 2023\n2019 - 2021",
        "CGPA 8.7/10 2016 - 2020",
        "Infosys 01.2019 - 12.2021",
        "B.Tech 2016 2017 2018 2019 2020",
        "Jan 2019\n2020\n2021\n2022\n2023",
    ],
)
def test_dates_not_phones(t):
    assert r(t) == t


@pytest.mark.parametrize("p", ["+91 98765 43210", "(555) 123-4567", "555.123.4567", "98765-43210"])
def test_real_phones_still_redacted(p):
    assert r(f"call {p} today") == "call [PHONE] today"


def test_phone_does_not_span_newlines():
    assert r("1234567\n890123") == "1234567\n890123"
    assert r("Phone: 12345\n67890") == "Phone: 12345\n67890"


def test_possessive_names():
    assert r("Asha Rao's projects", names=["Asha Rao"]) == "[NAME]'s projects"
    assert r("Asha Rao’s projects", names=["Asha Rao"]) == "[NAME]’s projects"
    assert r("Rao's", names=["Asha Rao"]) == "[NAME]'s"
    assert r("Raos", names=["Asha Rao"]) == "Raos"
    assert r("Rao'x", names=["Asha Rao"]) == "Rao'x"
