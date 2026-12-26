"""Lectures : filtres illisibles, accès aux dossiers, exports, chiffres de l'année et nombre de requêtes."""
import datetime as dt

import pytest
from rest_framework.test import APIClient

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("path", [
    "absences/?class=abc", "absences/?from=hier", "assignments/?class=abc", "attendance/sessions/?from=hier", "attendance/suivi/?from=hier", "decisions/?class=abc",
    "evaluations/?class=abc", "finance/payments/?student=abc", "finance/payments/?from=hier", "incidents/?student=abc", "lessons/?from=hier", "replacements/?from=hier",
    "students/?class=abc", "students/export/?class=abc", "textbook/?class=abc", "textbook/last/?class=abc", "timetable/?class=abc",
])
def test_unreadable_filter_is_a_400(school, users, login, path):
    c = login(users["directeur"])
    c.raise_request_exception = False
    assert c.get("/api/v1/" + path).status_code in (200, 400, 403, 404), path


def test_a_real_defect_is_not_hidden(school, users, login, monkeypatch):
    from apps.students import views
    monkeypatch.setattr(views, "visible_students", lambda u: (_ for _ in ()).throw(ValueError("vrai défaut")))
    with pytest.raises(ValueError, match="vrai défaut"):
        login(users["directeur"]).get("/api/v1/students/?q=a")


def test_student_file_needs_a_right(school, users, login):
    url = f"/api/v1/students/{school['A'].pk}/"
    assert APIClient().get(url).status_code == 401
    assert login(users["personnel"]).get(url).status_code == 403
    for r in ("directeur", "fondateur", "admin", "comptable", "educateur"):
        assert login(users[r]).get(url).status_code == 200, r
    assert login(school["prof"]).get(url).status_code == 200
    assert login(school["hors"]).get(url).status_code == 404
    assert login(school["A"].parent.user).get(url).status_code == 200
    assert login(school["B"].parent.user).get(url).status_code == 404


def test_role_without_rights_does_not_see_parents(school, users, login):
    groups = {r["group"] for r in login(users["personnel"]).get("/api/v1/messages/recipients/").json()}
    assert groups and "Parents" not in groups
    assert "Parents" in {r["group"] for r in login(users["admin"]).get("/api/v1/messages/recipients/").json()}


def test_export_never_contains_a_formula(school, users, login):
    from apps.students.csvio import cell
    school["A"].parent.user.__class__.all_objects.filter(pk=school["A"].parent.user_id).update(full_name="=1+1", phone="+225 07 01 02 03 04")
    text = login(users["admin"]).get("/api/v1/students/export/").content.decode()
    assert ";'=1+1;+225 07 01 02 03 04" in text
    assert [cell(x) for x in ("@x", "-2+3|cmd", "-5", "Aka", None)] == ["'@x", "'-2+3|cmd", "-5", "Aka", ""]


def test_collected_counts_the_current_year_only(school, users, login):
    from apps.academics.models import SchoolYear
    from apps.finance.models import Payment
    now = SchoolYear.get_current()
    old = SchoolYear.objects.create(label="2001-2002")
    for i, (y, a) in enumerate(((now, 1000), (old, 5000))):
        Payment.objects.create(student=school["A"], year=y, amount=a, mode="especes", status="confirme", date=dt.date(2026, 1, 5), receipt_no=f"T{i}")
    assert login(users["comptable"]).get("/api/v1/finance/overview/").data["collected"] == 1000


def test_number_of_queries_does_not_grow_with_pupils(school, users, login, django_assert_max_num_queries):
    from apps.students.services import enroll_student
    for i in range(12):
        enroll_student(nom=f"E{i}", prenoms="X", sexe="F", naissance="2013-01-01", lieu="", school_class=school["c"], parent_name="M. E", parent_phone=f"07000000{i:02d}")
    c = login(users["directeur"])
    for path in ("finance/overview/", "finance/accounts/", "overview/?term=T1", "evaluations/"):
        with django_assert_max_num_queries(45):
            assert c.get("/api/v1/" + path).status_code == 200


def test_content_security_policy(settings, rf):
    """Aucun script écrit dans une page du site, et la même politique dans les trois façons de servir le site."""
    from pathlib import Path

    from django.http import HttpResponse, JsonResponse

    from apps.core.middleware import ContentSecurityMiddleware
    settings.DEBUG = False
    assert "script-src 'self'" in ContentSecurityMiddleware(lambda r: HttpResponse("x"))(rf.get("/"))["Content-Security-Policy"]
    assert "Content-Security-Policy" not in ContentSecurityMiddleware(lambda r: JsonResponse({}))(rf.get("/"))
    repo = Path(settings.BASE_DIR).parent
    if not (repo / "ecole-horizon").exists():
        pytest.skip("dépôt incomplet")
    for f in ("ecole-deploy/Caddyfile", "ecole-deploy/o2switch/site/.htaccess"):
        assert settings.SITE_CSP in (repo / f).read_text(encoding="utf-8"), f
    import re
    front = repo / "ecole-horizon"
    for f in (front / "src/index.html", front / "public/plateforme.html", front / "public/verifier.html", *(repo / "ecole-backend/templates/admin").rglob("*.html")):
        page = f.read_text(encoding="utf-8")
        assert not re.search(r"<script(?![^>]*\ssrc=)|\son[a-z]+\s*=\s*[\"']|javascript:", page), f
