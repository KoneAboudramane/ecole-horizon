"""Bulletin personnalisé demandé par l'école : elle envoie son modèle, la plateforme prépare la présentation, l'école la
voit, demande une correction ou la valide (elle s'applique alors à ses bulletins). Seuls les bons comptes y ont accès."""
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from rest_framework.test import APIClient

from apps.academics.models import SchoolSettings
from apps.accounts.models import User
from apps.core.models import DemandeBulletin
from apps.notifications.models import Notification

from .test_grades import world  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db
PDF = b"%PDF-1.4\n% modele de bulletin\n"
PROP = {"groupes": [{"nom": "Lettres", "matieres": ["fr", "an"]}, {"nom": "Sciences", "matieres": ["ma"]}], "pied": "Merci"}


@pytest.fixture
def pf():
    call_command("create_platform_admin", username="root", name="Root", password="secret1")
    c = APIClient()
    r = c.post("/api/v1/auth/login/", {"ecole": "plateforme", "username": "root", "password": "secret1"}, format="json")
    assert r.status_code == 200, r.content
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
    return c


def send(client, content=PDF, name="bulletin.pdf", remarque="Nos matières sont groupées."):
    return client.post("/api/v1/bulletin-demandes/", {"fichier": SimpleUploadedFile(name, content), "remarque": remarque}, format="multipart")


def test_full_journey(world, users, login, client, pf):  # noqa: F811
    login(users["enseignant"])
    assert send(client).status_code == 403                                    # réservé à qui règle les paramètres
    login(users["directeur"])
    assert send(client, b"GIF89a....", "x.gif").status_code == 400            # ni photo ni PDF
    r = send(client)
    assert r.status_code == 201, r.content
    did = r.json()["id"]
    assert r.json()["statut"] == "envoyee" and r.json()["fichier_type"] == "application/pdf"
    assert send(client).status_code == 400                                    # une seule demande ouverte par cursus
    assert client.get(f"/api/v1/bulletin-demandes/{did}/fichier/").content == PDF
    assert client.post(f"/api/v1/bulletin-demandes/{did}/valider/").status_code == 400   # rien à valider encore

    # La plateforme voit la demande, le modèle, les matières de l'école
    lst = pf.get("/api/v1/plateforme/bulletins/").json()
    assert lst["a_traiter"] == 1 and lst["demandes"][0]["remarque"] == "Nos matières sont groupées."
    assert pf.get(f"/api/v1/plateforme/bulletins/{did}/fichier/").content == PDF
    det = pf.get(f"/api/v1/plateforme/bulletins/{did}/").json()
    assert {"fr", "ma", "an"} <= {m["code"] for m in det["matieres"]} and det["presentation_actuelle"] == {}
    assert pf.patch(f"/api/v1/plateforme/bulletins/{did}/", {"statut": "en_cours"}, format="json").json()["statut"] == "en_cours"
    assert pf.patch(f"/api/v1/plateforme/bulletins/{did}/", {"proposition": {"groupes": [{"nom": "X", "matieres": ["zz"]}]}}, format="json").status_code == 400
    r = pf.post(f"/api/v1/plateforme/bulletins/{did}/essai.pdf", {"proposition": PROP, "template": "classique"}, format="json")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    r = pf.patch(f"/api/v1/plateforme/bulletins/{did}/", {"proposition": PROP, "message": "Voici votre bulletin.", "envoyer": True}, format="json")
    assert r.status_code == 200 and r.json()["statut"] == "prete"
    assert Notification.objects.filter(user=users["directeur"], page="parametres").exists()   # la direction est prévenue
    assert SchoolSettings.load().bulletin == {}                               # rien ne change avant la validation de l'école

    # L'école demande une correction, la plateforme renvoie, l'école valide
    assert client.post(f"/api/v1/bulletin-demandes/{did}/corriger/", {"correction": ""}, format="json").status_code == 400
    r = client.post(f"/api/v1/bulletin-demandes/{did}/corriger/", {"correction": "Ajoutez l’EPS aux Sciences."}, format="json")
    assert r.json()["statut"] == "a_corriger"
    assert pf.get("/api/v1/plateforme/bulletins/").json()["a_traiter"] == 1
    prop2 = {**PROP, "groupes": [PROP["groupes"][0], {"nom": "Sciences", "matieres": ["ma", "eps"]}]}
    assert pf.patch(f"/api/v1/plateforme/bulletins/{did}/", {"proposition": prop2, "envoyer": True}, format="json").json()["statut"] == "prete"
    r = client.post(f"/api/v1/bulletin-demandes/{did}/valider/")
    assert r.status_code == 200 and r.json()["statut"] == "validee"
    b = SchoolSettings.load().bulletin
    assert b["groupes"][1]["matieres"] == ["ma", "eps"] and b["pied"] == "Merci"
    assert pf.patch(f"/api/v1/plateforme/bulletins/{did}/", {"message": "x"}, format="json").status_code == 400   # demande close
    assert send(client).status_code == 201                                    # une nouvelle demande est possible


def test_schools_only_see_their_requests(world, users, login, client, pf):  # noqa: F811
    from apps.core.schools import create_school
    from apps.core.tenancy import tenant_context
    login(users["directeur"])
    did = send(client).json()["id"]
    autre, _ = create_school(code="autre", nom="Autre école", director="Mme X", director_email="x@a.test", secretary="S")
    with tenant_context(autre):
        d2 = User.objects.get(role="directeur")
    d2.set_password("secret1")
    d2.must_change_password = False
    d2.save()
    c2 = APIClient()
    r = c2.post("/api/v1/auth/login/", {"ecole": "autre", "username": d2.username, "password": "secret1"}, format="json")
    c2.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
    assert c2.get("/api/v1/bulletin-demandes/").json() == []
    assert c2.get(f"/api/v1/bulletin-demandes/{did}/fichier/").status_code == 404
    assert c2.post(f"/api/v1/bulletin-demandes/{did}/annuler/").status_code == 404
    assert client.get("/api/v1/plateforme/bulletins/").status_code in (401, 403)       # le portail est réservé à la plateforme
    assert client.post(f"/api/v1/bulletin-demandes/{did}/annuler/").json()["statut"] == "annulee"
    assert DemandeBulletin.objects.get(pk=did).statut == "annulee"
