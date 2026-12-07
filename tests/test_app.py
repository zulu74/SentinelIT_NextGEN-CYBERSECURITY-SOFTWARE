"""Security behaviour of the dashboard prototype (login, roles, no default credentials)."""
import pytest

import app as sentinel

ADMIN = ("admin@test.local", "a-long-test-password-1")


@pytest.fixture(scope="module", autouse=True)
def _db():
    sentinel.init_database()


@pytest.fixture
def client():
    sentinel.app.config["TESTING"] = True
    sentinel._FAILED_LOGINS.clear()
    return sentinel.app.test_client()


def login(client, email, password):
    return client.post("/login", data={"email": email, "password": password})


def test_old_hardcoded_secrets_are_gone():
    assert sentinel.app.config["SECRET_KEY"] not in ("supersecretkey", "sentinel-secret-key")
    source = open(sentinel.__file__, encoding="utf-8").read()
    assert "admin123" not in source
    assert "supersecretkey" not in source


def test_default_admin_password_does_not_work(client):
    assert "Invalid email or password" in login(client, "admin@sentinelit.com", "admin123").text
    assert "Invalid email or password" in login(client, ADMIN[0], "admin123").text


def test_configured_admin_can_log_in(client):
    r = login(client, *ADMIN)
    assert r.status_code == 302 and r.headers["Location"].endswith("/dashboard")


@pytest.mark.parametrize("path", ["/dashboard", "/user_management", "/api/threat_logs",
                                  "/api/system_metrics", "/amp_grid_dashboard"])
def test_pages_require_login(client, path):
    r = client.get(path)
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_login_is_throttled_after_repeated_failures(client):
    for _ in range(5):
        login(client, ADMIN[0], "wrong-password")
    r = login(client, *ADMIN)  # even the right password is refused during the lockout window
    assert r.status_code == 429


def test_non_admin_cannot_add_users(client):
    from werkzeug.security import generate_password_hash
    with sentinel.app.app_context():
        if not sentinel.User.query.filter_by(email="analyst@test.local").first():
            sentinel.db.session.add(sentinel.User(
                email="analyst@test.local", password=generate_password_hash("analyst-password-1"),
                role="user"))
            sentinel.db.session.commit()
    login(client, "analyst@test.local", "analyst-password-1")
    r = client.post("/add_user", data={"email": "x@test.local", "role": "admin"})
    assert r.get_json()["success"] is False


def test_admin_adds_user_with_random_temporary_password(client):
    login(client, *ADMIN)
    msgs = []
    for n in range(2):
        r = client.post("/add_user", data={"email": f"new{n}@test.local", "role": "user"})
        body = r.get_json()
        assert body["success"] is True
        msgs.append(body["message"].split("Temporary password: ")[1])
    assert msgs[0] != msgs[1] and all(len(m) >= 12 for m in msgs)
    assert not any(m.startswith("TempPass") for m in msgs)


def test_admin_cannot_create_unknown_role_or_bad_email(client):
    login(client, *ADMIN)
    assert client.post("/add_user", data={"email": "no-at-sign", "role": "user"}).get_json()["success"] is False
    assert client.post("/add_user", data={"email": "r@test.local", "role": "root"}).get_json()["success"] is False


def test_no_demo_rows_unless_asked():
    with sentinel.app.app_context():
        assert sentinel.ThreatLog.query.count() == 0


def test_dashboard_labels_demo_data(client):
    login(client, *ADMIN)
    assert "static sample data" in client.get("/amp_grid_dashboard").text


def test_security_headers(client):
    r = client.get("/login")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "DENY"
