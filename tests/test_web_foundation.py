from app.extensions import db
from app.models import Teacher


def test_admin_redirects_anonymous_user_to_login(client):
    response = client.get("/admin")

    assert response.status_code == 302
    assert response.headers["Location"] == "/admin/login"


def test_change_password_redirects_anonymous_user_to_login(client):
    response = client.get("/admin/change-password")

    assert response.status_code == 302
    assert response.headers["Location"] == "/admin/login"


def test_must_change_password_blocks_dashboard(app, logged_in_client):
    with app.app_context():
        teacher = db.session.execute(db.select(Teacher)).scalar_one()
        teacher.must_change_password = True
        db.session.commit()

    response = logged_in_client.get("/admin")

    assert response.status_code == 302
    assert response.headers["Location"].endswith("/admin/change-password")


def test_login_page_contains_local_assets_and_csrf_meta(client):
    response = client.get("/admin/login")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "/static/admin/app.css" in body
    assert "/static/admin/app.js" in body
    assert 'name="csrf-token"' in body
    assert 'id="login-form"' in body
    assert "cdn." not in body.lower()


def test_authenticated_admin_renders_navigation_shell(logged_in_client):
    response = logged_in_client.get("/admin")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "任务总览" in body
    assert 'href="/admin"' in body
    assert 'href="/admin/classes"' in body
    assert 'href="/admin/tasks"' in body
    assert 'href="/admin/audit"' in body
    assert 'id="error-region"' in body
    assert "teacher" in body


def test_forced_password_change_page_renders_form(app, logged_in_client):
    with app.app_context():
        teacher = db.session.execute(db.select(Teacher)).scalar_one()
        teacher.must_change_password = True
        db.session.commit()

    response = logged_in_client.get("/admin/change-password")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert 'id="change-password-form"' in body
    assert 'name="csrf-token"' in body
    assert "请设置新密码" in body


def test_static_design_system_uses_approved_tokens_and_dimensions(client):
    response = client.get("/static/admin/app.css")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    for token in (
        "#172033",
        "#697386",
        "#102A43",
        "#0F766E",
        "#E7F5F2",
        "#2563A8",
        "#067647",
        "#B7791F",
        "#B42318",
        "#6941C6",
        "#F3F6FA",
        "#E2E8F0",
    ):
        assert token in body
    assert "--sidebar-width: 238px" in body
    assert "--topbar-height: 72px" in body
    assert "cdn." not in body.lower()


def test_local_module_wires_same_origin_api_and_csrf(client):
    response = client.get("/static/admin/app.js")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "export async function api" in body
    assert 'credentials: "same-origin"' in body
    assert '"X-CSRF-Token": csrf' in body
    assert 'window.location.assign("/admin/login")' in body
    assert "cdn." not in body.lower()


def test_inactive_teacher_redirected_to_login(app, logged_in_client):
    with app.app_context():
        teacher = db.session.execute(db.select(Teacher)).scalar_one()
        teacher.is_active = False
        db.session.commit()

    response = logged_in_client.get("/admin")

    assert response.status_code == 302
    assert response.headers["Location"] == "/admin/login"
