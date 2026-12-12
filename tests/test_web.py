from pathlib import Path

from conftest import PASSWORD
from streamlit.testing.v1 import AppTest

from attendance import web
from attendance.config import Paths, Settings
from attendance.service import Service

ROOT = Path(__file__).resolve().parents[1]


def build_app(monkeypatch, service, token=None):
    monkeypatch.setattr(web, "get_service", lambda: service)
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=20)
    if token:
        app.session_state["token"] = token
    app.run()
    assert not app.exception
    return app


def test_first_run_setup_form(monkeypatch, tmp_path, engine):
    service = Service(Paths(tmp_path), Settings(), False, lambda: engine)
    app = build_app(monkeypatch, service)
    assert "administrator" in app.markdown[0].value.lower() or app.text_input
    app.text_input[0].set_value("Administrator")
    app.text_input[1].set_value("admin")
    app.text_input[2].set_value(PASSWORD)
    app.text_input[3].set_value(PASSWORD)
    app.button[0].click().run()
    assert not app.exception
    assert service.auth.has_accounts()
    service.close()


def test_teacher_login_and_navigation(monkeypatch, enrolled):
    service, _, _ = enrolled
    app = build_app(monkeypatch, service)
    app.text_input[0].set_value("teacher")
    app.text_input[1].set_value(PASSWORD)
    app.button[0].click().run()
    assert not app.exception
    assert app.sidebar.radio[0].options == ["Attendance", "Results & reports"]
    assert app.selectbox[0].value == "A"
    app.text_input[0].set_value("Math")
    next(b for b in app.button if b.label == "Start session").click().run()
    assert not app.exception
    assert service.sessions(app.session_state["token"])
    next(b for b in app.button if b.label == "Sign out").click().run()
    assert not app.exception
    assert "token" not in app.session_state


def test_admin_pages_render_without_errors(monkeypatch, enrolled):
    service, admin, _ = enrolled
    app = build_app(monkeypatch, service, admin)
    for page in ["Administration", "Enroll students", "Results & reports", "Attendance"]:
        app.sidebar.radio[0].set_value(page).run()
        assert not app.exception


def test_review_results_and_report_controls_render(monkeypatch, enrolled, photo, engine):
    service, admin, teacher = enrolled
    session = service.create_session(teacher, "A", "Math")
    engine.mode = "unknown"
    service.enqueue(teacher, "attendance", "A", [photo], session_id=session)
    service.worker.run_one()
    app = build_app(monkeypatch, service, teacher)
    app.sidebar.radio[0].set_value("Results & reports").run()
    assert not app.exception
    assert any(button.label == "Confirm identity" for button in app.button)
    assert any(button.label == "Prepare CSV and Excel" for button in app.button)
    next(b for b in app.button if b.label == "Prepare CSV and Excel").click().run()
    assert not app.exception
    assert len(app.get("download_button")) == 2
