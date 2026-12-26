"""Qui gère quel compte, coupure des sessions, mots de passe, connexion : les règles de sécurité des comptes."""
import io

import pytest
from PIL import Image
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.accounts.passwords import too_simple
from apps.core.models import PlatformLog

pytestmark = pytest.mark.django_db
U = "/api/v1/users/"
LOGIN = "/api/v1/auth/login/"


def session(user, password="secret1"):
    r = APIClient().post(LOGIN, {"username": user.username, "password": password}, format="json")
    assert r.status_code == 200, r.content
    c = APIClient()
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
    c.refresh = r.data["refresh"]
    return c


def renew(c):
    return APIClient().post("/api/v1/auth/refresh/", {"refresh": c.refresh}, format="json").status_code


@pytest.mark.parametrize("actor", ["admin", "informatique"])
@pytest.mark.parametrize("target", ["fondateur", "directeur", "comptable"])
def test_nobody_takes_over_a_more_powerful_account(users, actor, target):
    c, t = session(users[actor]), users[target]
    assert c.post(f"{U}{t.pk}/reset-password/").status_code == 403
    assert c.post(f"{U}{t.pk}/toggle-active/").status_code == 403
    assert c.patch(f"{U}{t.pk}/", {"email": "pirate@x.ci"}, format="json").status_code == 403      # l'e-mail sert au mot de passe oublié
    assert c.post(U, {"name": "Faux Chef", "role": target, "username": "faux1", "email": "f@x.ci"}, format="json").status_code == 403
    assert c.patch(f"{U}{users['enseignant'].pk}/", {"role": target}, format="json").status_code == 403
    t.refresh_from_db()
    assert t.check_password("secret1") and t.is_active and t.email != "pirate@x.ci"


def test_daily_work_still_possible(users):
    sec, it = session(users["admin"]), session(users["informatique"])
    for r in ("enseignant", "educateur", "parent", "eleve"):
        assert sec.post(f"{U}{users[r].pk}/reset-password/").status_code == 200, r
        assert it.post(f"{U}{users[r].pk}/reset-password/").status_code == 200, r
    assert sec.post(f"{U}{users['informatique'].pk}/reset-password/").status_code == 200
    assert it.post(f"{U}{users['admin'].pk}/reset-password/").status_code in (401, 403)


def test_founder_manages_everyone(users):
    f = session(users["fondateur"])
    for r in ("directeur", "comptable", "admin", "informatique", "enseignant"):
        assert f.post(f"{U}{users[r].pk}/reset-password/").status_code == 200, r
    assert f.post(U, {"name": "Mme Adjointe", "role": "directeur", "username": "adj", "email": "adj@x.ci"}, format="json").status_code == 201


def test_list_and_choices_tell_what_is_manageable(users):
    sec = session(users["admin"])
    rows = {u["username"]: u["gerable"] for u in sec.get(f"{U}?page_size=100").data["results"]}
    assert rows["enseignant"] and rows["admin"] and not rows["fondateur"] and not rows["comptable"]
    keys = {r["key"] for r in sec.get("/api/v1/roles/choices/").data}
    assert "enseignant" in keys and not keys & {"fondateur", "directeur", "comptable"}


def test_school_without_founder(make_user):
    d, compta = make_user("directeur"), make_user("comptable")
    r = Role.objects.get(key="directeur")
    r.perms = sorted({*r.perms, "roles.manage", "accounts"})
    r.save()
    c = session(d)
    assert c.post(f"{U}{compta.pk}/reset-password/").status_code == 200
    f = make_user("fondateur")                                       # un fondateur arrive : le directeur ne gère plus la direction
    assert c.post(f"{U}{f.pk}/reset-password/").status_code == 403


def test_password_change_cuts_other_sessions_and_keeps_this_one(users):
    u = users["enseignant"]
    here, other = session(u), session(u)
    r = here.post("/api/v1/me/password/", {"current": "secret1", "new": "Kpalimé-7", "confirm": "Kpalimé-7"}, format="json")
    assert r.status_code == 200
    assert other.get("/api/v1/me/").status_code == 401 and renew(other) == 401
    here.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
    here.refresh = r.data["refresh"]
    assert here.get("/api/v1/me/").status_code == 200 and renew(here) == 200


def test_reset_and_deactivation_cut_sessions(users):
    sec = session(users["admin"])
    a, b = session(users["enseignant"]), session(users["educateur"])
    sec.post(f"{U}{users['enseignant'].pk}/reset-password/")
    assert a.get("/api/v1/me/").status_code == 401 and renew(a) == 401
    for _ in range(2):      # désactivé puis réactivé : l'ancienne session ne revit pas
        sec.post(f"{U}{users['educateur'].pk}/toggle-active/")
    assert renew(b) == 401


def test_temporary_password_opens_nothing_else(make_user):
    c = session(make_user("comptable", must_change_password=True))
    assert c.get("/api/v1/me/").status_code == 200
    r = c.get("/api/v1/finance/payments/")
    assert r.status_code == 403 and "mot de passe" in r.data["detail"]


@pytest.mark.parametrize("role,pwd,ok", [
    ("parent", "123456", False), ("parent", "111111", False), ("parent", "azerty", False), ("parent", "kpalo7", True), ("parent", "kpa7", False),
    ("comptable", "kpalo7", False), ("comptable", "password", False), ("comptable", "abcdefgh", False), ("comptable", "Kpalimé-7", True),
])
def test_password_rules(make_user, role, pwd, ok):
    c = session(make_user(role))
    assert (c.post("/api/v1/me/password/", {"current": "secret1", "new": pwd, "confirm": pwd}, format="json").status_code == 200) is ok


def test_password_is_not_the_identity(make_user):
    u = make_user("parent", username="0701020304", phone="07 01 02 03 04", full_name="Kone Awa")
    assert too_simple("0701020304", u) and too_simple("koneawa", u) and not too_simple("kpalo7", u)


def test_unknown_account_answers_like_a_real_one(users):
    c = APIClient()
    codes = {n: [c.post(LOGIN, {"username": n, "password": "faux"}, format="json").status_code for _ in range(7)] for n in ("enseignant", "nexistepas")}
    assert codes["enseignant"] == codes["nexistepas"] == [401] * 5 + [429] * 2


def test_family_name_is_kept_by_the_school(users):
    p = session(users["parent"])
    assert p.patch("/api/v1/me/", {"name": "=HYPERLINK(1)"}, format="json").status_code == 400
    assert p.patch("/api/v1/me/", {"name": users["parent"].full_name, "phone": "0700000001"}, format="json").status_code == 200
    assert session(users["enseignant"]).patch("/api/v1/me/", {"name": "Nouveau Nom"}, format="json").status_code == 200


def test_photo_is_rewritten(users, settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    b = io.BytesIO()
    exif = Image.Exif()
    exif[0x010F] = "MarqueSecrete"
    Image.new("RGB", (1200, 900), "red").save(b, "JPEG", exif=exif)
    b.write(b"<script>alert(1)</script>")
    b.seek(0)
    b.name = "piege.html"
    from django.core.files.uploadedfile import SimpleUploadedFile
    c = session(users["parent"])
    r = c.post("/api/v1/me/photo/", {"photo": SimpleUploadedFile("piege.html", b.getvalue(), content_type="image/jpeg")}, format="multipart")
    assert r.status_code == 200 and r.data["photo"].endswith(".jpg")
    raw = next(tmp_path.rglob("*.jpg")).read_bytes()
    assert b"MarqueSecrete" not in raw and b"<script>" not in raw and max(Image.open(io.BytesIO(raw)).size) == 800
    bad = c.post("/api/v1/me/photo/", {"photo": SimpleUploadedFile("x.png", b"pas une image", content_type="image/png")}, format="multipart")
    assert bad.status_code == 400


def test_django_admin_login_locks_after_failures(db, settings, client):
    from django.core.management import call_command
    from django.test import Client
    call_command("create_platform_admin", username="root", name="Root", password="secret1")
    c, url = Client(), f"/{settings.ADMIN_URL}login/"
    for _ in range(settings.LOGIN_MAX_ATTEMPTS):
        assert c.post(url, {"username": "root", "password": "faux"}).status_code == 200
    assert User.all_objects.get(username="root").is_locked
    r = c.post(url, {"username": "root", "password": "secret1"})
    assert r.status_code == 200 and "Trop de tentatives" in r.content.decode()      # même le bon mot de passe attend
    assert PlatformLog.objects.filter(action="Connexion refusée").count() == settings.LOGIN_MAX_ATTEMPTS
    User.all_objects.filter(username="root").update(locked_until=None)
    assert c.post(url, {"username": "root", "password": "secret1"}).status_code == 302


def test_existing_schools_keep_someone_in_charge(make_user):
    """Migration 0009 : le fondateur reçoit les comptes ; sans fondateur, c'est le directeur."""
    from importlib import import_module

    from django.apps import apps
    donner = import_module("apps.accounts.migrations.0009_fondateur_gere_les_comptes").donner

    def perms(key):
        return set(Role.objects.get(key=key).perms)
    d = make_user("directeur")
    for key, retire in (("fondateur", {"accounts"}), ("directeur", {"accounts", "roles.manage"})):
        r = Role.objects.get(key=key)
        r.perms = sorted(set(r.perms) - retire)
        r.save()
    f = make_user("fondateur")
    donner(apps, None)
    assert "accounts" in perms("fondateur") and not {"accounts", "roles.manage"} & perms("directeur")
    f.is_active = False
    f.save()
    donner(apps, None)
    assert {"accounts", "roles.manage"} <= perms("directeur")
    compta = make_user("comptable")
    assert session(d).post(f"{U}{compta.pk}/reset-password/").status_code == 200
