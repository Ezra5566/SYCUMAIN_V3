"""Stage C1 section-enrollment UI contract.

The screen reuses the existing endpoint, so these tests verify the endpoint
matrix the screen depends on: both staff roles succeed, Teacher and Student are
denied, duplicate and capacity rules refuse without a partial write, invalid
identifiers are reported, and an earlier intake requires a recorded reason.
All data is synthetic and rolled back with the test session.
"""

from __future__ import annotations

import uuid
from datetime import date, timedelta

from app.auth.service import hash_password
from app.models.academic import (
    AcademicPeriod,
    ClassSection,
    ClassSectionProgramOffering,
    Course,
    Enrollment,
    ProgramOffering,
)
from app.models.identity import Student, User

API = "/api/v1"
PASSWORD = "password123"


def _login(client, email: str) -> None:
    response = client.post(
        f"{API}/auth/login", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text


def _logout(client) -> None:
    client.post(f"{API}/auth/logout")


def _student(db, tag: str) -> Student:
    user = User(
        email=f"c1-{tag}@test.local",
        username=f"c1-{tag}",
        hashed_password=hash_password(PASSWORD),
        full_name=f"C1 {tag}",
        is_active=True,
    )
    db.add(user)
    db.flush()
    record = Student(
        user_id=user.id,
        student_id=f"C1-{tag.upper()}",
        first_name="C1",
        last_name=tag,
        status="ACTIVE",
    )
    db.add(record)
    db.flush()
    return record


class World:
    def __init__(self, db, tag: str, *, capacity: int = 10):
        self.period = AcademicPeriod(
            name=f"C1 {tag}",
            code=f"C1-{uuid.uuid4().hex[:8].upper()}",
            start_date=date.today() - timedelta(days=30),
            end_date=date.today() + timedelta(days=120),
            status="ACTIVE",
        )
        self.earlier = AcademicPeriod(
            name=f"C1 earlier {tag}",
            code=f"C1E-{uuid.uuid4().hex[:8].upper()}",
            start_date=date.today() - timedelta(days=500),
            end_date=date.today() - timedelta(days=300),
            status="COMPLETED",
        )
        db.add_all([self.period, self.earlier])
        db.flush()
        self.course = Course(
            code=f"C1C{uuid.uuid4().hex[:6].upper()}",
            name=f"C1 course {tag}",
            program_id=None,
            credits=None,
        )
        db.add(self.course)
        db.flush()
        self.offering = ProgramOffering(
            academic_period_id=self.period.id,
            source_id=f"C1-OFF-{uuid.uuid4().hex[:6]}",
            source_key=f"c1-off-{uuid.uuid4().hex[:10]}",
            name=f"C1 offering {tag}",
        )
        db.add(self.offering)
        db.flush()
        self.section = ClassSection(
            course_id=self.course.id,
            academic_period_id=self.period.id,
            section_code="A",
            capacity=capacity,
            enrolled_count=0,
            status="ACTIVE",
        )
        self.earlier_section = ClassSection(
            course_id=self.course.id,
            academic_period_id=self.earlier.id,
            section_code="OLDA",
            capacity=5,
            enrolled_count=0,
            status="ACTIVE",
        )
        db.add_all([self.section, self.earlier_section])
        db.flush()
        db.add(
            ClassSectionProgramOffering(
                class_section_id=self.section.id,
                program_offering_id=self.offering.id,
            )
        )
        db.flush()
        self.first = _student(db, f"{tag}-a")
        self.second = _student(db, f"{tag}-b")
        db.commit()


def test_admin_and_management_enroll_and_lists_refresh(client, db_session):
    world = World(db_session, "staff")
    _login(client, "admin@school.portal")

    classes_before = client.get(f"{API}/academics/classes", params={"page_size": 100})
    assert classes_before.status_code == 200
    listed = next(
        item for item in classes_before.json()["items"] if item["id"] == str(world.section.id)
    )
    assert listed["enrolled_count"] == 0

    roster = client.get(f"{API}/academics/classes/{world.section.id}/enrollments")
    assert roster.status_code == 200
    assert roster.json() == []

    enrolled = client.post(
        f"{API}/academics/classes/{world.section.id}/enrollments",
        json={"student_id": str(world.first.id)},
    )
    assert enrolled.status_code == 201, enrolled.text
    assert enrolled.json()["status"] == "ENROLLED"
    assert enrolled.json()["student_name"] == "C1 staff-a"

    roster = client.get(f"{API}/academics/classes/{world.section.id}/enrollments")
    assert [row["student_id"] for row in roster.json()] == [str(world.first.id)]
    classes_after = client.get(f"{API}/academics/classes", params={"page_size": 100})
    refreshed = next(
        item for item in classes_after.json()["items"] if item["id"] == str(world.section.id)
    )
    assert refreshed["enrolled_count"] == 1

    _logout(client)
    _login(client, "management@school.portal")
    second = client.post(
        f"{API}/academics/classes/{world.earlier_section.id}/enrollments",
        json={
            "student_id": str(world.second.id),
            "authorization_reason": "Recorded by management for the earlier intake.",
            "authorization_reference": "C1-REF-002",
        },
    )
    assert second.status_code == 201, second.text
    assert second.json()["authorization_reference"] == "C1-REF-002"


def test_teacher_and_student_cannot_enroll_or_read_roster(client, db_session):
    world = World(db_session, "denied")

    for email in ("teacher@school.portal", "student@school.portal"):
        _login(client, email)
        created = client.post(
            f"{API}/academics/classes/{world.section.id}/enrollments",
            json={"student_id": str(world.first.id)},
        )
        assert created.status_code == 403, (email, created.text)
        roster = client.get(f"{API}/academics/classes/{world.section.id}/enrollments")
        assert roster.status_code == 403, (email, roster.text)
        _logout(client)


def test_duplicate_and_full_section_are_refused_without_writes(client, db_session):
    world = World(db_session, "limit", capacity=1)
    _login(client, "admin@school.portal")
    url = f"{API}/academics/classes/{world.section.id}/enrollments"

    first = client.post(url, json={"student_id": str(world.first.id)})
    assert first.status_code == 201, first.text

    duplicate = client.post(url, json={"student_id": str(world.first.id)})
    assert duplicate.status_code == 400
    assert "already enrolled" in duplicate.text.lower()

    full = client.post(url, json={"student_id": str(world.second.id)})
    assert full.status_code == 400
    assert "full capacity" in full.text.lower()

    active = (
        db_session.query(Enrollment)
        .filter(
            Enrollment.class_section_id == world.section.id,
            Enrollment.status == "ENROLLED",
        )
        .count()
    )
    db_session.refresh(world.section)
    assert active == 1
    assert world.section.enrolled_count == 1


def test_invalid_student_and_section_are_reported(client, db_session):
    world = World(db_session, "invalid")
    _login(client, "admin@school.portal")

    bad_student = client.post(
        f"{API}/academics/classes/{world.section.id}/enrollments",
        json={"student_id": str(uuid.uuid4())},
    )
    assert bad_student.status_code == 400
    assert "student not found" in bad_student.text.lower()

    bad_section = client.post(
        f"{API}/academics/classes/{uuid.uuid4()}/enrollments",
        json={"student_id": str(world.first.id)},
    )
    assert bad_section.status_code == 400
    assert "class section not found" in bad_section.text.lower()


def test_earlier_intake_requires_and_records_authorization(client, db_session):
    world = World(db_session, "intake")
    _login(client, "admin@school.portal")
    url = f"{API}/academics/classes/{world.earlier_section.id}/enrollments"

    refused = client.post(url, json={"student_id": str(world.first.id)})
    assert refused.status_code == 400, refused.text
    assert refused.json()["error"]["code"] == "EARLIER_INTAKE_REASON_REQUIRED"

    accepted = client.post(
        url,
        json={
            "student_id": str(world.first.id),
            "authorization_reason": "Late completion approved by the registrar.",
            "authorization_reference": "REG-2025-77",
        },
    )
    assert accepted.status_code == 201, accepted.text
    body = accepted.json()
    assert body["authorization_reason"] == "Late completion approved by the registrar."
    assert body["authorization_reference"] == "REG-2025-77"
    assert body["authorized_by_id"]
    assert body["authorized_at"]

    detail = client.get(
        f"{API}/academics/classes/{world.section.id}"
    )
    assert detail.status_code == 200
    assert [
        offering["id"] for offering in detail.json()["program_offerings"]
    ] == [str(world.offering.id)]


def test_section_payload_carries_the_capacity_and_program_context(client, db_session):
    world = World(db_session, "context", capacity=7)
    _login(client, "admin@school.portal")
    response = client.get(
        f"{API}/academics/classes", params={"page_size": 100}
    )
    assert response.status_code == 200
    listed = next(
        item for item in response.json()["items"] if item["id"] == str(world.section.id)
    )
    assert listed["capacity"] == 7
    assert listed["enrolled_count"] == 0
    assert listed["academic_period_id"] == str(world.period.id)
    assert listed["course_code"] == world.course.code
    assert listed["section_code"] == "A"
