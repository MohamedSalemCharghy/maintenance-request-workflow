from datetime import date, datetime, timedelta
from pathlib import Path
import random

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import Column, Date, DateTime, ForeignKey, Integer, MetaData, String, Table, Text, insert, select, update

from production_utils import (
    apply_named_migration,
    configure_logging,
    create_app_engine,
    ensure_authorized_session,
    ensure_core_tables,
    load_audit_events,
    load_settings,
    record_audit_event,
    render_shell,
    seed_admin_user,
    validate_runtime_settings,
)

BASE_DIR = Path(__file__).resolve().parent
APP_SLUG = "maintenance-request-workflow"
APP_NAME = "Maintenance Request & Workflow Tracker"
ACCENT = "#4d9ee4"
SETTINGS = load_settings(APP_SLUG, APP_NAME, BASE_DIR, "maintenance.db")
ENGINE = create_app_engine(SETTINGS.database_url)

METADATA = MetaData()

tickets = Table(
    "maintenance_tickets",
    METADATA,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("equipment", String(128), nullable=False),
    Column("issue_type", String(64), nullable=False),
    Column("priority", String(32), nullable=False),
    Column("requested_date", Date, nullable=False),
    Column("status", String(32), nullable=False),
    Column("technician", String(128), nullable=False),
    Column("spare_parts", Text, nullable=True),
    Column("downtime_min", Integer, nullable=False),
    Column("response_min", Integer, nullable=False, default=0),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("created_by", String(128), nullable=False),
    Column("closed_at", DateTime(timezone=True), nullable=True),
)

ticket_events = Table(
    "maintenance_ticket_events",
    METADATA,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("ticket_id", Integer, ForeignKey("maintenance_tickets.id"), nullable=False),
    Column("from_status", String(32), nullable=True),
    Column("to_status", String(32), nullable=False),
    Column("comment", Text, nullable=True),
    Column("actor", String(128), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

VALID_TRANSITIONS = {
    "Open": {"Assigned", "Completed"},
    "Assigned": {"In Progress", "Completed"},
    "In Progress": {"Completed"},
    "Completed": set(),
}


def run_migrations() -> bool:
    return apply_named_migration(
        ENGINE,
        "001_initial",
        "Create maintenance ticket schema",
        lambda engine: METADATA.create_all(engine),
    )


def setup_database() -> None:
    run_migrations()
    with ENGINE.begin() as conn:
        existing = conn.execute(select(tickets.c.id)).first()
        if existing is not None or not SETTINGS.seed_demo_data:
            return
        random.seed(13)
        equipment = ["CNC-07", "Fanuc Cell", "Test Bench 4", "Pump Line 2", "Rotor Mill"]
        issues = ["Electrical", "Hydraulic", "Sensor", "Mechanical", "PLC"]
        priorities = ["Low", "Medium", "High", "Critical"]
        states = ["Open", "Assigned", "In Progress", "Completed"]
        technicians = ["T. Wolf", "N. Richter", "F. Wagner", "J. Koch"]
        today = datetime.now().astimezone()
        seeded_ids = []
        for index in range(48):
            created_at = today - timedelta(hours=index * 6)
            status = random.choices(states, weights=[2, 2, 2, 3])[0]
            response = random.randint(12, 240) if status != "Open" else 0
            closed_at = created_at + timedelta(minutes=response + random.randint(20, 360)) if status == "Completed" else None
            downtime = random.randint(10, 280)
            result = conn.execute(
                insert(tickets).values(
                    equipment=random.choice(equipment),
                    issue_type=random.choice(issues),
                    priority=random.choice(priorities),
                    requested_date=(today - timedelta(days=index % 20)).date(),
                    status=status,
                    technician=random.choice(technicians),
                    spare_parts=random.choice(["Bearing kit", "Sensor cable", "Seal set", "No spare part"]),
                    downtime_min=downtime,
                    response_min=response,
                    created_at=created_at,
                    updated_at=closed_at or created_at,
                    created_by="seed",
                    closed_at=closed_at,
                )
            )
            seeded_ids.append((result.inserted_primary_key[0], status, created_at))
        conn.execute(
            insert(ticket_events),
            [
                {
                    "ticket_id": ticket_id,
                    "from_status": None,
                    "to_status": status,
                    "comment": "Seeded event history",
                    "actor": "seed",
                    "created_at": created_at,
                }
                for ticket_id, status, created_at in seeded_ids
            ],
        )


def load_tickets() -> pd.DataFrame:
    with ENGINE.begin() as conn:
        data = pd.read_sql(select(tickets).order_by(tickets.c.created_at.desc(), tickets.c.id.desc()), conn)
    if not data.empty:
        for column in ["requested_date", "created_at", "updated_at", "closed_at"]:
            data[column] = pd.to_datetime(data[column])
    return data


def load_events() -> pd.DataFrame:
    with ENGINE.begin() as conn:
        data = pd.read_sql(select(ticket_events).order_by(ticket_events.c.created_at.desc(), ticket_events.c.id.desc()), conn)
    if not data.empty:
        data["created_at"] = pd.to_datetime(data["created_at"])
    return data


def create_ticket(payload: dict, actor: str) -> int:
    now = datetime.now().astimezone()
    with ENGINE.begin() as conn:
        result = conn.execute(
            insert(tickets).values(
                **payload,
                status="Open",
                response_min=0,
                created_at=now,
                updated_at=now,
                created_by=actor,
                closed_at=None,
            )
        )
        ticket_id = result.inserted_primary_key[0]
        conn.execute(
            insert(ticket_events).values(
                ticket_id=ticket_id,
                from_status=None,
                to_status="Open",
                comment="Ticket created",
                actor=actor,
                created_at=now,
            )
        )
    return ticket_id


def update_ticket_status(ticket_id: int, new_status: str, technician: str, spare_parts: str, comment: str, actor: str) -> str | None:
    with ENGINE.begin() as conn:
        current = conn.execute(select(tickets).where(tickets.c.id == ticket_id)).mappings().first()
        if current is None:
            return "Ticket not found."
        current_status = current["status"]
        if new_status == current_status:
            return "Choose a different status to record a transition."
        if new_status not in VALID_TRANSITIONS.get(current_status, set()):
            return f"Transition from {current_status} to {new_status} is not allowed."

        now = datetime.now().astimezone()
        response_min = current["response_min"]
        if response_min == 0 and new_status in {"Assigned", "In Progress", "Completed"}:
            created_at = pd.Timestamp(current["created_at"]).to_pydatetime()
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=now.tzinfo)
            response_min = int((now - created_at).total_seconds() / 60)
        conn.execute(
            update(tickets)
            .where(tickets.c.id == ticket_id)
            .values(
                status=new_status,
                technician=technician,
                spare_parts=spare_parts,
                response_min=response_min,
                updated_at=now,
                closed_at=now if new_status == "Completed" else None,
            )
        )
        conn.execute(
            insert(ticket_events).values(
                ticket_id=ticket_id,
                from_status=current_status,
                to_status=new_status,
                comment=comment.strip(),
                actor=actor,
                created_at=now,
            )
        )
    return None


def main() -> None:
    configure_logging(SETTINGS)
    validate_runtime_settings(SETTINGS)
    render_shell(
        SETTINGS,
        ACCENT,
        APP_NAME,
        "Digital issue reporting with guarded workflow transitions, event history, technician assignment, and downtime visibility.",
        eyebrow="Industrial Maintenance Workflow",
    )
    ensure_core_tables(ENGINE)
    seed_admin_user(ENGINE, SETTINGS)
    current_user = ensure_authorized_session(ENGINE, SETTINGS, {"viewer", "operator", "engineer", "manager", "admin"})
    setup_database()

    data = load_tickets()
    events = load_events()
    can_edit = current_user.role in {"operator", "engineer", "manager", "admin"}

    with st.sidebar:
        st.subheader("Create Ticket")
        with st.form("ticket_form", clear_on_submit=True):
            equipment = st.text_input("Equipment", placeholder="CNC-07").strip()
            issue_type = st.selectbox("Issue Type", ["Electrical", "Hydraulic", "Sensor", "Mechanical", "PLC"])
            priority = st.selectbox("Priority", ["Low", "Medium", "High", "Critical"])
            requested_date = st.date_input("Requested Date", value=date.today())
            technician = st.selectbox("Technician", ["T. Wolf", "N. Richter", "F. Wagner", "J. Koch"])
            spare_parts = st.text_input("Spare Parts Note", placeholder="Bearing kit / part number")
            downtime = st.number_input("Estimated Downtime (min)", min_value=0, value=45, step=5)
            submitted = st.form_submit_button("Create request", disabled=not can_edit)
            if submitted:
                if not equipment:
                    st.error("Equipment is required.")
                else:
                    ticket_id = create_ticket(
                        {
                            "equipment": equipment,
                            "issue_type": issue_type,
                            "priority": priority,
                            "requested_date": requested_date,
                            "technician": technician,
                            "spare_parts": spare_parts.strip(),
                            "downtime_min": int(downtime),
                        },
                        current_user.username,
                    )
                    record_audit_event(
                        ENGINE,
                        SETTINGS,
                        current_user.username,
                        "ticket.created",
                        "maintenance_ticket",
                        str(ticket_id),
                        {"equipment": equipment, "priority": priority},
                    )
                    st.success(f"Maintenance request #{ticket_id} created.")
                    st.rerun()

        st.divider()
        st.subheader("Update Workflow State")
        ticket_options = {f"#{row.id} | {row.equipment} | {row.status}": int(row.id) for row in data.itertuples()}
        if ticket_options:
            ticket_label = st.selectbox("Select ticket", list(ticket_options.keys()))
            new_status = st.selectbox("New Status", ["Assigned", "In Progress", "Completed"])
            new_technician = st.selectbox("Technician owner", ["T. Wolf", "N. Richter", "F. Wagner", "J. Koch"])
            new_parts = st.text_input("Update spare parts note", key="parts_update")
            comment = st.text_area("Transition note", key="transition_note", max_chars=400)
            if st.button("Apply status update", use_container_width=True, disabled=not can_edit):
                selected_ticket = ticket_options[ticket_label]
                error = update_ticket_status(selected_ticket, new_status, new_technician, new_parts.strip(), comment, current_user.username)
                if error:
                    st.error(error)
                else:
                    record_audit_event(
                        ENGINE,
                        SETTINGS,
                        current_user.username,
                        "ticket.transition",
                        "maintenance_ticket",
                        str(selected_ticket),
                        {"new_status": new_status, "technician": new_technician},
                    )
                    st.success("Workflow state updated.")
                    st.rerun()

    data = load_tickets()
    events = load_events()
    open_items = data[data["status"] != "Completed"]
    sla_breach = data["response_min"].fillna(0).gt(120).sum()

    metric_1, metric_2, metric_3, metric_4 = st.columns(4)
    metric_1.metric("Open tickets", f"{len(open_items):,}")
    metric_2.metric("Avg response time", f"{data['response_min'].replace(0, pd.NA).dropna().mean():.0f} min")
    metric_3.metric("Avg downtime", f"{data['downtime_min'].mean():.0f} min")
    metric_4.metric("SLA breaches", f"{sla_breach:,}")

    status_counts = data.groupby("status", as_index=False).size()
    priority_counts = data.groupby(["priority", "equipment"], as_index=False).size()

    col_a, col_b = st.columns([0.95, 1.05])
    with col_a:
        fig_status = px.pie(status_counts, names="status", values="size", title="Workflow states", hole=0.48)
        fig_status.update_layout(paper_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(fig_status, use_container_width=True)
    with col_b:
        fig_priority = px.bar(
            priority_counts,
            x="equipment",
            y="size",
            color="priority",
            barmode="stack",
            title="Priority load by equipment",
            color_discrete_sequence=["#9fc7ef", "#73afe6", "#4d9ee4", "#1e6fb8"],
        )
        fig_priority.update_layout(plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(fig_priority, use_container_width=True)

    tab_queue, tab_history, tab_audit = st.tabs(["Active Queue", "Transition History", "Audit Trail"])
    with tab_queue:
        st.dataframe(data, use_container_width=True, hide_index=True)
    with tab_history:
        st.dataframe(events, use_container_width=True, hide_index=True)
    with tab_audit:
        st.dataframe(load_audit_events(ENGINE, SETTINGS, 40), use_container_width=True, hide_index=True)


if __name__ == "__main__":
    main()
