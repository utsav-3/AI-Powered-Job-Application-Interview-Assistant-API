import uuid
from datetime import datetime, timedelta, timezone

from tests.factories import make_application, make_user


def _payload(user, **kw):
    body = {
        "user_id": str(user.id),
        "company_name": "Acme",
        "job_title": "Engineer",
        "job_description": "Build things",
    }
    body.update(kw)
    return body


def test_root(client):
    r = client.get("/")
    assert r.status_code == 200
    assert r.json() == {"message": "Job Application API is running"}


def test_create_application_201(client, db_session):
    user = make_user(db_session)
    r = client.post("/applications", json=_payload(user))
    assert r.status_code == 201
    body = r.json()
    assert body["id"]
    assert body["status"] == "APPLIED"
    assert body["company_name"] == "Acme"


def test_create_application_unknown_user_404(client):
    r = client.post("/applications", json={
        "user_id": str(uuid.uuid4()), "company_name": "A",
        "job_title": "B", "job_description": "C"})
    assert r.status_code == 404
    assert r.json()["detail"] == "User not found"


def test_create_application_missing_field_422(client, db_session):
    user = make_user(db_session)
    body = _payload(user)
    del body["company_name"]
    assert client.post("/applications", json=body).status_code == 422


def test_list_applications_newest_first(client, db_session):
    user = make_user(db_session)
    # now() is fixed per transaction, so set created_at explicitly
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    first = make_application(db_session, user, company_name="First", created_at=base)
    second = make_application(db_session, user, company_name="Second", created_at=base + timedelta(days=1))
    r = client.get("/applications")
    assert r.status_code == 200
    ids = [a["id"] for a in r.json()]
    assert ids.index(str(second.id)) < ids.index(str(first.id))


def test_get_application_404(client):
    r = client.get(f"/applications/{uuid.uuid4()}")
    assert r.status_code == 404
    assert r.json()["detail"] == "Application not found"


def test_update_application_put(client, db_session):
    user = make_user(db_session)
    app = make_application(db_session, user)
    r = client.put(f"/applications/{app.id}", json=_payload(
        user, company_name="NewCo", job_title="Lead", job_description="Lead things"))
    assert r.status_code == 200
    body = r.json()
    assert body["company_name"] == "NewCo"
    assert body["job_title"] == "Lead"
    assert body["job_description"] == "Lead things"


def test_delete_application_204_then_404(client, db_session):
    user = make_user(db_session)
    app = make_application(db_session, user)
    assert client.delete(f"/applications/{app.id}").status_code == 204
    assert client.delete(f"/applications/{app.id}").status_code == 404


def test_patch_status_valid(client, db_session):
    user = make_user(db_session)
    app = make_application(db_session, user)
    r = client.patch(f"/applications/{app.id}/status", json={"status": "INTERVIEW"})
    assert r.status_code == 200
    assert r.json()["status"] == "INTERVIEW"


def test_patch_status_invalid_422(client, db_session):
    user = make_user(db_session)
    app = make_application(db_session, user)
    r = client.patch(f"/applications/{app.id}/status", json={"status": "HIRED"})
    assert r.status_code == 422


def test_oversized_job_description_422(client, db_session):
    user = make_user(db_session)
    body = _payload(user)
    body["job_description"] = "x" * 20001
    assert client.post("/applications", json=body).status_code == 422
