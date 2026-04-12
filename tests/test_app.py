from dataclasses import replace

import app
import production_utils


def build_isolated_app(tmp_path, monkeypatch):
    settings = replace(
        app.SETTINGS,
        database_url=f"sqlite:///{tmp_path / 'maintenance_test.db'}",
        require_login=False,
        seed_demo_data=True,
        base_dir=tmp_path,
    )
    engine = production_utils.create_app_engine(settings.database_url)
    monkeypatch.setattr(app, "SETTINGS", settings)
    monkeypatch.setattr(app, "ENGINE", engine)
    return engine


def test_create_ticket_and_transition_history(tmp_path, monkeypatch):
    engine = build_isolated_app(tmp_path, monkeypatch)
    app.setup_database()

    ticket_id = app.create_ticket(
        {
            "equipment": "CNC-07",
            "issue_type": "Electrical",
            "priority": "High",
            "requested_date": app.date.today(),
            "technician": "T. Wolf",
            "spare_parts": "Fuse kit",
            "downtime_min": 30,
        },
        "tester",
    )

    error = app.update_ticket_status(ticket_id, "Assigned", "T. Wolf", "Fuse kit", "Picked up", "tester")
    assert error is None

    events = app.load_events()
    ticket_events = events[events["ticket_id"] == ticket_id]
    assert len(ticket_events) == 2
    assert "Assigned" in ticket_events["to_status"].tolist()
    app.METADATA.drop_all(engine)


def test_invalid_transition_is_rejected(tmp_path, monkeypatch):
    engine = build_isolated_app(tmp_path, monkeypatch)
    app.setup_database()
    ticket_id = app.create_ticket(
        {
            "equipment": "Pump Line 2",
            "issue_type": "Sensor",
            "priority": "Medium",
            "requested_date": app.date.today(),
            "technician": "N. Richter",
            "spare_parts": "",
            "downtime_min": 20,
        },
        "tester",
    )
    error = app.update_ticket_status(ticket_id, "In Progress", "N. Richter", "", "", "tester")
    assert error is not None
    app.METADATA.drop_all(engine)
