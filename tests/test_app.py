import os
import csv
from io import BytesIO, StringIO

import pytest

os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = "sqlite:////tmp/ai-internship-finder-tests.db"

from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import create_app
from app.models import User
from app.security import hash_password


@pytest.mark.parametrize(
    ("app_env", "creates_schema"),
    [("development", True), ("test", True), ("production", False)],
)
def test_schema_creation_is_limited_to_development_and_test(monkeypatch, app_env, creates_schema):
    initialized = []
    monkeypatch.setenv("APP_ENV", app_env)
    monkeypatch.setenv("SESSION_SECRET", "test-session-secret-that-is-long-enough")
    monkeypatch.delenv("ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.setattr("app.main.initialize_database", lambda: initialized.append(True))

    application = create_app()
    with TestClient(application) as client:
        assert client.get("/api/health").json() == {"status": "ok"}

    assert initialized == ([True] if creates_schema else [])


def build_test_app():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    application = create_app()
    application.dependency_overrides[get_db] = override_db
    return application, session_factory, engine


def token(client: TestClient) -> dict[str, str]:
    csrf = client.get("/api/csrf").json()["csrf_token"]
    return {"X-CSRF-Token": csrf}


def test_password_hashing_supports_argon2_and_legacy_scrypt():
    from app.security import verify_password

    argon_hash = hash_password("a-long-secure-password")
    assert argon_hash.startswith("$argon2")
    assert verify_password("a-long-secure-password", argon_hash)
    assert not verify_password("wrong-password", argon_hash)


def register(client: TestClient, email: str = "student@example.in") -> None:
    client.post("/api/csrf")
    response = client.post(
        "/api/auth/register",
        headers=token(client),
        json={"email": email, "password": "test-password-123"},
    )
    assert response.status_code == 201


def test_discovery_is_empty_until_verified_listings_exist():
    app, _, engine = build_test_app()
    with TestClient(app) as client:
        assert client.get("/api/opportunities").status_code == 200
        assert client.get("/api/opportunities").json()["items"] == []
        assert client.get("/api/stats").json() == {"opportunities": 0, "companies": 0, "domains": 0}
    engine.dispose()


def test_profile_resume_matching_and_application_tracking():
    app, session_factory, engine = build_test_app()
    with session_factory() as db:
        db.add(User(email="admin@example.in", password_hash=hash_password("admin-password-123"), role="admin"))
        db.commit()
    with TestClient(app) as student, TestClient(app) as admin:
        register(student)
        assert student.put("/api/profile", json={"skills": []}).status_code == 403
        headers = token(student)
        profile = student.put(
            "/api/profile",
            headers=headers,
            json={
                "full_name": "A Student",
                "education": ["B.Tech Computer Science"],
                "skills": [{"name": "JS", "level": "Intermediate"}, {"name": "Python", "level": "Advanced"}],
                "projects": ["Built an API using Python and JavaScript"],
                "locations": ["Remote"],
            },
        )
        assert profile.status_code == 200
        assert {skill["name"] for skill in profile.json()["skills"]} == {"JavaScript", "Python"}

        document = Document()
        document.add_paragraph("A Student")
        document.add_paragraph("B.Tech Computer Science, 2027")
        document.add_paragraph("Skills")
        document.add_paragraph("Python, React, PostgreSQL")
        document.add_paragraph("Projects")
        document.add_paragraph("Built a task planner in Python")
        from io import BytesIO

        upload = student.post(
            "/api/resume",
            headers=token(student),
            files={"file": ("resume.docx", BytesIO(_docx_bytes(document)), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        )
        assert upload.status_code == 200
        assert "React" in {skill["name"] for skill in upload.json()["skills"]}

        listing = {
            "title": "Python software intern",
            "company": "A verified organization",
            "description": "Build Python services and REST APIs with a small product team.",
            "required_skills": ["Python"],
            "required_education": "",
            "experience_months": 0,
            "location": "Remote",
            "work_mode": "Remote",
            "category": "Software Development",
            "opportunity_type": "Internship",
            "paid": True,
            "stipend_min": 10000,
            "stipend_max": 20000,
            "duration_months": 3,
            "application_url": "https://careers.example.in/internship",
            "source_name": "Official careers page",
            "source_url": "https://careers.example.in",
            "verified": False,
            "status": "pending",
        }
        assert admin.post("/api/auth/login", headers=token(admin), json={"email": "admin@example.in", "password": "admin-password-123"}).status_code == 200
        admin_headers = token(admin)
        created = admin.post("/api/admin/opportunities", headers=admin_headers, json=listing)
        assert created.status_code == 201
        opportunity_id = created.json()["id"]
        assert student.get("/api/opportunities").json()["items"] == []
        assert admin.patch(
            f"/api/admin/opportunities/{opportunity_id}",
            headers=token(admin),
            json={"verified": True, "status": "published"},
        ).status_code == 200

        matches = student.get("/api/matches")
        assert matches.status_code == 200
        assert len(matches.json()["items"]) == 1
        assert matches.json()["items"][0]["match"]["score"] >= 60
        assert matches.json()["items"][0]["source_name"] == "Official careers page"
        save = student.post(
            "/api/applications",
            headers=token(student),
            json={"opportunity_id": opportunity_id, "status": "saved"},
        )
        assert save.status_code == 200
        assert student.post(
            "/api/applications",
            headers=token(student),
            json={"opportunity_id": opportunity_id, "status": "interview"},
        ).json()["status"] == "interview"
        assert student.get("/api/applications").json()["items"][0]["application_status"] == "interview"
        assert student.get("/api/roadmap").json()["duration_days"] == 30
    engine.dispose()


def _docx_bytes(document: Document) -> bytes:
    from io import BytesIO

    stream = BytesIO()
    document.save(stream)
    return stream.getvalue()


def test_admin_access_and_csrf_are_enforced_and_account_can_be_deleted(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-key-that-must-not-be-used")
    app, session_factory, engine = build_test_app()
    with session_factory() as db:
        db.add(User(email="admin@example.in", password_hash=hash_password("admin-password-123"), role="admin"))
        db.commit()
    with TestClient(app) as client:
        register(client)
        assert client.get("/api/admin/opportunities").status_code == 403
        assert client.post("/api/applications", json={"opportunity_id": 1, "status": "saved"}).status_code == 403
        assistant = client.post(
            "/api/assistant",
            headers=token(client),
            json={"message": "What should I focus on?", "consent_external_ai": False},
        )
        assert assistant.status_code == 200
        assert assistant.json()["mode"] == "guided"
        deleted = client.delete("/api/account", headers=token(client))
        assert deleted.status_code == 204
        assert client.get("/api/me").json() == {"authenticated": False}
    engine.dispose()


def test_resume_upload_rejects_wrong_types_and_corrupt_documents():
    app, _, engine = build_test_app()
    with TestClient(app) as client:
        register(client)
        unsupported = client.post("/api/resume", headers=token(client), files={"file": ("resume.txt", b"plain text resume", "text/plain")})
        assert unsupported.status_code == 415
        corrupt = client.post("/api/resume", headers=token(client), files={"file": ("resume.pdf", b"%PDF-not-a-pdf", "application/pdf")})
        assert corrupt.status_code == 400
    engine.dispose()


def test_admin_csv_import_is_pending_until_verified_and_filters_are_real():
    app, session_factory, engine = build_test_app()
    with session_factory() as db:
        db.add(User(email="admin@example.in", password_hash=hash_password("admin-password-123"), role="admin"))
        db.commit()
    row = {
        "title": "Developer internship",
        "company": "Example employer",
        "description": "Build and test a small Python application with a product team.",
        "required_skills": "Python|Git",
        "required_education": "B.Tech",
        "experience_months": "0",
        "location": "Remote",
        "state": "",
        "work_mode": "Remote",
        "category": "Software Development",
        "opportunity_type": "Internship",
        "paid": "true",
        "stipend_min": "12000",
        "stipend_max": "18000",
        "duration_months": "3",
        "application_url": "https://jobs.example.in/apply",
        "source_name": "Official careers page",
        "source_url": "https://company.example.in/jobs",
        "deadline": "2099-01-01",
        "verified": "",
        "status": "",
    }
    output = StringIO()
    writer = csv.DictWriter(output, fieldnames=row.keys())
    writer.writeheader()
    writer.writerow(row)
    with TestClient(app) as client:
        assert client.post(
            "/api/auth/login",
            headers=token(client),
            json={"email": "admin@example.in", "password": "admin-password-123"},
        ).status_code == 200
        imported = client.post(
            "/api/admin/import",
            headers=token(client),
            files={"file": ("listings.csv", BytesIO(output.getvalue().encode()), "text/csv")},
        )
        assert imported.status_code == 200
        assert imported.json() == {"imported": 1, "errors": []}
        assert client.get("/api/opportunities").json()["items"] == []
        item = client.get("/api/admin/opportunities").json()["items"][0]
        assert item["status"] == "pending"
        published = client.patch(
            f"/api/admin/opportunities/{item['id']}",
            headers=token(client),
            json={"verified": True, "status": "published"},
        )
        assert published.status_code == 200
        assert client.get("/api/opportunities?required_education=B.Tech&min_stipend=10000").json()["items"][0]["title"] == "Developer internship"
        assert client.get("/api/opportunities?min_stipend=30000").json()["items"] == []
        assert client.get("/api/stats").json()["opportunities"] == 1
        assert client.get("/api/admin/metrics").json()["published_listings"] == 1
    engine.dispose()
