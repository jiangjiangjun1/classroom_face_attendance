import io

from openpyxl import Workbook

from app.extensions import db
from app.models import Student


def _create_class(client, code="CS-01"):
    response = client.post(
        "/api/v1/classes",
        json={"class_code": code, "name": "计算机科学与技术 1 班"},
        headers=client.csrf_headers,
    )
    assert response.status_code == 200
    return response.get_json()["data"]["id"]


def test_create_and_list_owned_classes(logged_in_client):
    class_id = _create_class(logged_in_client)

    response = logged_in_client.get("/api/v1/classes")

    assert response.status_code == 200
    rows = response.get_json()["data"]
    assert rows == [
        {
            "id": class_id,
            "class_code": "CS-01",
            "name": "计算机科学与技术 1 班",
            "teacher_id": rows[0]["teacher_id"],
            "is_active": True,
        }
    ]


def test_import_roster_from_xlsx(logged_in_client, roster_workbook):
    class_id = _create_class(logged_in_client)

    response = logged_in_client.post(
        f"/api/v1/classes/{class_id}/roster/import",
        data={"file": (roster_workbook, "roster.xlsx")},
        headers=logged_in_client.csrf_headers,
        content_type="multipart/form-data",
    )

    assert response.status_code == 200
    assert response.get_json()["data"]["imported"] == 2

    roster = logged_in_client.get(f"/api/v1/classes/{class_id}/roster")
    assert roster.status_code == 200
    assert [row["student_no"] for row in roster.get_json()["data"]] == [
        "2550307103",
        "2550307104",
    ]


def test_import_rejects_duplicate_student_number_in_file(
    app, logged_in_client
):
    class_id = _create_class(logged_in_client)
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["学号", "姓名"])
    sheet.append(["2550307103", "陈思远"])
    sheet.append(["2550307103", "林可欣"])
    stream = io.BytesIO()
    workbook.save(stream)
    stream.seek(0)

    response = logged_in_client.post(
        f"/api/v1/classes/{class_id}/roster/import",
        data={"file": (stream, "roster.xlsx")},
        headers=logged_in_client.csrf_headers,
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    assert response.get_json()["code"] == 10001
    with app.app_context():
        assert db.session.execute(db.select(Student)).all() == []


def test_import_requires_student_and_name_headers(logged_in_client):
    class_id = _create_class(logged_in_client)
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["编号", "学生"])
    stream = io.BytesIO()
    workbook.save(stream)
    stream.seek(0)

    response = logged_in_client.post(
        f"/api/v1/classes/{class_id}/roster/import",
        data={"file": (stream, "roster.xlsx")},
        headers=logged_in_client.csrf_headers,
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    assert "表头" in response.get_json()["message"]


def test_import_rejects_name_conflict_for_existing_student(
    logged_in_client, roster_workbook
):
    class_id = _create_class(logged_in_client)
    logged_in_client.post(
        f"/api/v1/classes/{class_id}/roster/import",
        data={"file": (roster_workbook, "roster.xlsx")},
        headers=logged_in_client.csrf_headers,
        content_type="multipart/form-data",
    )

    conflicting = Workbook()
    sheet = conflicting.active
    sheet.append(["学号", "姓名"])
    sheet.append(["2550307103", "另一个姓名"])
    stream = io.BytesIO()
    conflicting.save(stream)
    stream.seek(0)
    response = logged_in_client.post(
        f"/api/v1/classes/{class_id}/roster/import",
        data={"file": (stream, "conflict.xlsx")},
        headers=logged_in_client.csrf_headers,
        content_type="multipart/form-data",
    )

    assert response.status_code == 409
    assert "姓名与已有记录不一致" in response.get_json()["message"]
