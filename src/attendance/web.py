"""Streamlit presentation layer. All authorization and writes go through Service."""

import sqlite3

import streamlit as st

from attendance.service import Service


@st.cache_resource
def get_service():
    return Service()


def action(function, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except (ValueError, PermissionError, sqlite3.IntegrityError) as error:
        st.error(str(error))
        return None


def sign_in(service):
    with st.container(key="auth_form"):
        st.title("Classroom Attendance")
        if not service.auth.has_accounts():
            st.write("Create the university administrator account.")
            st.caption("Complete setup on this server before giving teachers access.")
            with st.form("bootstrap", clear_on_submit=True):
                name = st.text_input("Display name")
                username = st.text_input("Username")
                password = st.text_input(
                    "Password", type="password", help="At least 12 characters."
                )
                confirmation = st.text_input("Confirm password", type="password")
                submit = st.form_submit_button(
                    "Create administrator", type="primary", use_container_width=True
                )
            if submit:
                if password != confirmation:
                    st.error("The passwords do not match.")
                else:
                    try:
                        service.auth.bootstrap(username, name, password)
                        st.success("Administrator created. Sign in to continue.")
                        st.rerun()
                    except (ValueError, PermissionError) as error:
                        st.error(str(error))
        else:
            st.write("Sign in to your university attendance workspace.")
            with st.form("login", clear_on_submit=True):
                username = st.text_input("Username")
                password = st.text_input("Password", type="password")
                submit = st.form_submit_button("Sign in", type="primary", use_container_width=True)
            if submit:
                token = action(service.auth.login, username, password)
                if token:
                    st.session_state["token"] = token
                    st.rerun()


def photo_input(key, multiple=False):
    source = st.radio("Photo source", ["Upload", "Camera"], horizontal=True, key=f"{key}_source")
    if source == "Upload":
        files = st.file_uploader(
            "Enrollment portraits" if multiple else "Class photograph",
            type=["jpg", "jpeg", "png", "webp"],
            accept_multiple_files=multiple,
            key=f"{key}_files",
        )
        if multiple:
            return [file.getvalue() for file in files]
        return [files.getvalue()] if files else []
    photo = st.camera_input("Take a photograph", key=f"{key}_camera")
    return [photo.getvalue()] if photo else []


@st.fragment(run_every="2s")
def roster_panel(service, token, session_id):
    rows = service.roster(token, session_id)
    present = sum(r["Status"] == "Present" for r in rows)
    left, right = st.columns(2)
    left.metric("Present", present)
    right.metric("Not confirmed", len(rows) - present)
    st.dataframe(
        [{k: r[k] for k in ("Roll number", "Name", "Status", "Source")} for r in rows],
        hide_index=True,
        use_container_width=True,
    )


@st.fragment(run_every="2s")
def job_panel(service, token, job_id):
    job, faces = service.job(token, job_id)
    if job["state"] in {"queued", "processing"}:
        st.info(
            "Photo queued. Results will appear here automatically."
            if job["state"] == "queued"
            else "Recognizing faces. You can keep this page open."
        )
        return
    if job["state"] == "failed":
        st.error(job["message"])
        return
    st.success(job["message"])
    if job["preview"]:
        st.image(
            job["preview"],
            caption="Face numbers correspond to the results below.",
            use_container_width=True,
        )
    if not faces:
        return
    st.dataframe(
        [
            {
                "Face": f["face_index"],
                "Student": f["name"] or "Not confirmed",
                "Roll number": f["roll_number"] or "",
                "Decision": f["decision"],
                "Details": f["reason"],
            }
            for f in faces
        ],
        hide_index=True,
        use_container_width=True,
    )
    session = service.session(token, job["session_id"])
    pending = [f for f in faces if f["decision"] == "pending"]
    if not pending:
        return
    st.subheader("Review uncertain faces")
    if session["ended_at"]:
        st.info("This session is closed. Unresolved students remain Not confirmed.")
        return
    rows = service.roster(token, job["session_id"])
    # Roster IDs come from the server-side snapshot, never an arbitrary client selection.
    students = service.students(token, job["class_name"])
    rolls = {r["Roll number"] for r in rows}
    assigned = {f["student_id"] for f in faces if f["student_id"] is not None}
    options = {
        s["id"]: f"{s['roll_number']} · {s['name']}"
        for s in students
        if s["roll_number"] in rolls and s["id"] not in assigned
    }
    for face in pending:
        with st.expander(f"Face #{face['face_index']} · {face['reason']}"):
            image_col, form_col = st.columns([1, 3])
            image_col.image(face["crop"], width=160)
            with form_col, st.form(f"review_{job_id}_{face['face_index']}"):
                selected = st.selectbox(
                    "Identify student",
                    [None, *options],
                    format_func=lambda value: options.get(value, "Select a student"),
                )
                confirm = st.form_submit_button("Confirm identity", type="primary")
                ignore = st.form_submit_button("Skip this face")
            if confirm:
                if selected is None:
                    st.warning("Select a student first.")
                else:
                    try:
                        service.review(token, job_id, face["face_index"], selected)
                        st.rerun()
                    except (ValueError, PermissionError) as error:
                        st.error(str(error))
            if ignore:
                service.review(token, job_id, face["face_index"])
                st.rerun()


def attendance_page(service, token):
    st.title("Class photo attendance")
    st.write("Choose your class, add a photograph, and review the attendance.")
    classes = service.classes(token)
    if not classes:
        st.info("No classes assigned yet. Ask the administrator to create or assign your class.")
        return
    class_name = st.selectbox("Class", classes)
    sessions = [
        s
        for s in service.sessions(token)
        if s["class_name"] == class_name and not s["ended_at"] and s["mode"] == "photo"
    ]
    mapping = {s["id"]: s for s in sessions}
    active = st.session_state.get("active_session", 0)
    choices = [0, *mapping]
    index = choices.index(active) if active in choices else 0
    selected = st.selectbox(
        "Attendance session",
        choices,
        index=index,
        format_func=lambda value: (
            "Start a new session"
            if value == 0
            else f"#{value} · {mapping[value]['subject']} · {mapping[value]['started_at'][:16]}"
        ),
    )
    if selected == 0:
        with st.form("new_session", clear_on_submit=True):
            subject = st.text_input(
                "Subject or session name", placeholder="e.g. Computer Vision · Lecture 4"
            )
            submit = st.form_submit_button("Start session", type="primary")
        if submit:
            session_id = action(service.create_session, token, class_name, subject)
            if session_id:
                st.session_state["active_session"] = session_id
                st.rerun()
        return
    st.session_state["active_session"] = selected
    upload, summary = st.columns([1.45, 1], gap="large")
    with upload:
        with st.container(border=True):
            st.subheader("Add a class photo")
            st.caption(
                "Use a sharp photograph with visible faces. Add more photos to cover missed students."
            )
            images = photo_input(f"attendance_{selected}")
            if st.button("Process photograph", type="primary", disabled=not images):
                job_id = action(
                    service.enqueue, token, "attendance", class_name, images, session_id=selected
                )
                if job_id:
                    st.session_state["last_job"] = job_id
        jobs = service.jobs(token, selected)
        if jobs:
            job_map = {j["id"]: j for j in jobs}
            last = st.session_state.get("last_job")
            job_ids = list(job_map)
            job_id = st.selectbox(
                "Photo results",
                job_ids,
                index=job_ids.index(last) if last in job_ids else 0,
                format_func=lambda value: (
                    f"{job_map[value]['created_at'][11:19]} · {job_map[value]['state']} · {value[:6]}"
                ),
            )
            job_panel(service, token, job_id)
    with summary:
        st.subheader("Session attendance")
        roster_panel(service, token, selected)
        st.caption("Students who are not recognized remain Not confirmed.")
        if st.button("Finish session", use_container_width=True):
            result = action(service.finish, token, selected)
            if result:
                st.session_state.pop("active_session", None)
                st.success("Session saved. Reports are available in Results & reports.")
                st.rerun()


def reports_page(service, token):
    st.title("Results & reports")
    sessions = service.sessions(token)
    if not sessions:
        st.info("No attendance sessions yet.")
        return
    mapping = {s["id"]: s for s in sessions}
    selected = st.selectbox(
        "Session",
        list(mapping),
        format_func=lambda value: (
            f"#{value} · {mapping[value]['class_name']} · {mapping[value]['subject']}"
        ),
    )
    roster_panel(service, token, selected)
    if st.button("Prepare CSV and Excel", type="primary"):
        files = action(service.export, token, selected)
        if files:
            st.session_state["report_download"] = (
                selected,
                files[0].read_bytes(),
                files[1].read_bytes(),
            )
    download = st.session_state.get("report_download")
    if download and download[0] == selected:
        csv_col, xlsx_col = st.columns(2)
        csv_col.download_button(
            "Download CSV", download[1], f"attendance-{selected}.csv", "text/csv"
        )
        xlsx_col.download_button(
            "Download Excel",
            download[2],
            f"attendance-{selected}.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    jobs = [j for j in service.jobs(token, selected) if j["kind"] == "attendance"]
    if jobs:
        job_map = {j["id"]: j for j in jobs}
        job_id = st.selectbox(
            "Review photo",
            list(job_map),
            format_func=lambda value: f"{job_map[value]['created_at']} · {job_map[value]['state']}",
        )
        job_panel(service, token, job_id)


def enrollment_page(service, token):
    st.title("Enroll students")
    st.write("Create the central reference gallery before teachers take attendance.")
    classes = service.classes(token)
    if not classes:
        st.info("Create a class in Administration first.")
        return
    class_name = st.selectbox("Class", classes, key="enrollment_class")
    name = st.text_input("Student name")
    roll = st.text_input("Roll number")
    st.caption(
        "Upload 1–12 individual portraits of the same student. Three or more varied, clear portraits are recommended."
    )
    images = photo_input("enrollment", multiple=True)
    if st.button("Enroll student", type="primary", disabled=not images):
        job = action(service.enqueue, token, "enrollment", class_name, images, name=name, roll=roll)
        if job:
            st.session_state["enrollment_job"] = job
    job = st.session_state.get("enrollment_job")
    if job:
        enrollment_status(service, token, job)
    st.subheader("Enrolled students")
    st.dataframe(service.students(token, class_name), hide_index=True, use_container_width=True)


@st.fragment(run_every="2s")
def enrollment_status(service, token, job_id):
    job, _ = service.job(token, job_id)
    if job["state"] == "failed":
        st.error(job["message"])
    elif job["state"] == "completed":
        st.success(job["message"])
        st.caption("Refresh the page to update the student list.")
    else:
        st.info("Enrollment queued." if job["state"] == "queued" else "Checking reference faces...")


def administration_page(service, token):
    st.title("Administration")
    st.write("Manage classes and teacher access.")
    left, right = st.columns(2, gap="large")
    with left, st.container(border=True):
        st.subheader("Create a class")
        with st.form("class", clear_on_submit=True):
            name = st.text_input("Class name")
            submit = st.form_submit_button("Create class")
        if submit:
            service.create_class(token, name)
            st.rerun()
        st.subheader("Add a teacher")
        with st.form("teacher", clear_on_submit=True):
            username = st.text_input("Teacher username")
            name = st.text_input("Teacher name")
            password = st.text_input(
                "Initial password", type="password", help="At least 12 characters."
            )
            assigned = st.multiselect("Assigned classes", service.classes(token))
            submit = st.form_submit_button("Create teacher", type="primary")
        if submit:
            result = action(service.create_teacher, token, username, name, password, assigned)
            if result:
                st.success("Teacher account created.")
    with right, st.container(border=True):
        st.subheader("Teacher permissions")
        teachers = [t for t in service.teachers(token) if t["role"] == "teacher"]
        if teachers:
            mapping = {t["id"]: t for t in teachers}
            teacher = st.selectbox(
                "Teacher", list(mapping), format_func=lambda value: mapping[value]["display_name"]
            )
            with st.form("permissions"):
                assigned = st.multiselect(
                    "Allow access to classes",
                    service.classes(token),
                    default=service.teacher_assignments(token, teacher),
                    key=f"permissions_{teacher}",
                )
                save = st.form_submit_button("Save assignments")
            if save:
                service.assign_classes(token, teacher, assigned)
                st.success("Class assignments updated.")
        else:
            st.info("No teacher accounts yet.")


def main():
    st.set_page_config(page_title="Classroom Attendance", page_icon="📷", layout="wide")
    st.markdown(
        """<style>
    .stApp {font-family: 'Segoe UI', sans-serif;}
    .block-container {padding-top: 2rem; max-width: 1280px;}
    [data-testid="stSidebar"] {border-right: 1px solid #e5eaf2;}
    h1 {letter-spacing: -0.035em;}
    .st-key-auth_form {max-width: 480px; margin-inline: auto;}
    </style>""",
        unsafe_allow_html=True,
    )
    service = get_service()
    token = st.session_state.get("token")
    if not token:
        sign_in(service)
        return
    try:
        actor = service.actor(token)
    except PermissionError:
        st.session_state.clear()
        st.rerun()
        return
    with st.sidebar:
        st.title("Classroom")
        st.caption("University attendance")
        st.write(actor.display_name)
        pages = ["Attendance", "Results & reports"]
        if actor.role == "admin":
            pages += ["Enroll students", "Administration"]
        page = st.radio("Workspace", pages, label_visibility="collapsed")
        st.divider()
        st.caption("Recognition and records stay on the university server.")
        if st.button("Sign out", use_container_width=True):
            service.auth.logout(token)
            st.session_state.clear()
            st.rerun()
    try:
        {
            "Attendance": attendance_page,
            "Results & reports": reports_page,
            "Enroll students": enrollment_page,
            "Administration": administration_page,
        }[page](service, token)
    except (PermissionError, ValueError, sqlite3.IntegrityError) as error:
        st.error(str(error))
