from context_builder import build_analysis_prompt, build_application_context
from tests.factories import make_application, make_profile, make_user


def test_prompt_excludes_name_and_email(db_session):
    user = make_user(db_session, name="Asha Verma", email="asha@example.com")
    profile = make_profile(db_session, user, headline="Engineer")
    app = make_application(db_session, user)

    context = build_application_context(app, user, profile, [])
    prompt = build_analysis_prompt(context)

    assert "Asha Verma" not in prompt
    assert "asha@example.com" not in prompt
    assert "Name:" not in prompt
    assert "Email:" not in prompt
    assert "name" not in context["candidate"]
    assert "email" not in context["candidate"]
