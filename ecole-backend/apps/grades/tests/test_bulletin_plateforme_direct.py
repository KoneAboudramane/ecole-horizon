"""Bulletin d'une école modifié directement par la plateforme, depuis la fiche de l'école (l'école a appelé) :
appliqué tout de suite, réservé aux administrateurs de la plateforme, contrôlé comme dans les paramètres de l'école."""
import base64
import io

import pytest
from django.core.management import call_command
from PIL import Image
from rest_framework.test import APIClient

from apps.academics.models import Cursus, SchoolSettings
from apps.core.models import DemandeBulletin
from apps.notifications.models import Notification

from .test_grades import world  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db


@pytest.fixture
def pf():
    call_command("create_platform_admin", username="root", name="Root", password="secret1")
    c = APIClient()
    tok = c.post("/api/v1/auth/login/", {"ecole": "plateforme", "username": "root", "password": "secret1"}, format="json").data["access"]
    c.credentials(HTTP_AUTHORIZATION=f"Bearer {tok}")
    return c


def _png():
    b = io.BytesIO()
    Image.new("RGB", (60, 40), (200, 30, 30)).save(b, "PNG")
    return "data:image/png;base64," + base64.b64encode(b.getvalue()).decode()


def test_platform_edits_the_school_bulletin_directly(world, users, login, client, pf):  # noqa: F811
    etab = users["directeur"].etablissement_id
    cur = Cursus.all_objects.filter(etablissement_id=etab).order_by("ordre", "id").first()
    url = f"/api/v1/plateforme/etablissements/{etab}/cursus/{cur.pk}/bulletin/"
    r = pf.get(url).json()
    assert r["presentation"] == {} and r["template"] == "classique" and r["demande"] is None
    assert {"fr", "ma"} <= {m["code"] for m in r["matieres"]}

    # Contrôles : matière inconnue, modèle inconnu
    assert pf.patch(url, {"presentation": {"groupes": [{"nom": "X", "matieres": ["zz"]}]}}, format="json").status_code == 400
    assert pf.patch(url, {"template": "baroque"}, format="json").status_code == 400
    assert pf.patch(url, {"modele_sur_mesure": "inconnu"}, format="json").status_code == 400

    # PDF d'essai : rien n'est enregistré
    pdf = pf.post(url + "essai.pdf", {"presentation": {"groupes": [{"nom": "Lettres", "matieres": ["fr"]}]}, "template": "moderne"}, format="json")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert SchoolSettings.load().bulletin == {}

    # Appliqué tout de suite, et l'école le voit dans ses paramètres
    pres = {"groupes": [{"nom": "Lettres", "matieres": ["fr"]}], "titre": "BULLETIN · {periode}"}
    r = pf.patch(url, {"presentation": pres, "template": "compact", "images": {"tampon": _png()}, "prevenir": True}, format="json")
    assert r.status_code == 200, r.content
    cfg = SchoolSettings.load()
    assert cfg.bulletin["groupes"][0]["nom"] == "Lettres" and cfg.bulletin["titre"] == "BULLETIN · {periode}"
    assert cfg.template == "compact" and set(cfg.bulletin_images) == {"tampon"}
    assert Notification.objects.filter(user=users["directeur"]).exists()
    login(users["directeur"])
    assert client.get("/api/v1/settings/").json()["bulletin"]["groupes"][0]["nom"] == "Lettres"
    assert client.get(f"/api/v1/students/{world['A'].pk}/bulletin.pdf?term=T1").status_code == 200

    # Retour au bulletin habituel ; une image retirée
    assert pf.patch(url, {"presentation": {}, "images": {"tampon": ""}, "template": "classique"}, format="json").status_code == 200
    cfg = SchoolSettings.load()
    assert cfg.bulletin == {} and cfg.bulletin_images == {} and cfg.template == "classique"

    # Modèle sur mesure attribué puis retiré ; la demande ouverte de l'école est signalée
    assert pf.patch(url, {"modele_sur_mesure": "tableau_simple"}, format="json").json()["modele_sur_mesure"] == "tableau_simple"
    assert pf.patch(url, {"modele_sur_mesure": ""}, format="json").status_code == 200
    DemandeBulletin.objects.create(etablissement_id=etab, cursus=cur, fichier=b"%PDF", fichier_nom="m.pdf", fichier_type="application/pdf")
    assert pf.get(url).json()["demande"]["statut"] == "envoyee"


def test_platform_deposits_the_school_model_then_applies_it(world, users, login, client, pf):  # noqa: F811
    from django.core.files.uploadedfile import SimpleUploadedFile
    etab = users["directeur"].etablissement_id
    cur = Cursus.all_objects.filter(etablissement_id=etab).order_by("ordre", "id").first()
    url = f"/api/v1/plateforme/etablissements/{etab}/cursus/{cur.pk}/bulletin/"
    bad = pf.post(url + "modele/", {"fichier": SimpleUploadedFile("x.txt", b"hello", content_type="text/plain")}, format="multipart")
    assert bad.status_code == 400
    r = pf.post(url + "modele/", {"fichier": SimpleUploadedFile("modele bulletin.pdf", b"%PDF-1.4 test", content_type="application/pdf"),
                                  "remarque": "Reçu par WhatsApp"}, format="multipart")
    assert r.status_code == 201, r.content
    s = r.json()
    assert s["demande"]["statut"] == "en_cours" and s["demande"]["par_plateforme"] is True
    assert s["modeles"][0]["fichier_nom"] == "modele-bulletin.pdf" and s["modeles"][0]["remarque"] == "Reçu par WhatsApp"
    d = DemandeBulletin.objects.get(pk=s["demande"]["id"])
    assert pf.get(f"/api/v1/plateforme/bulletins/{d.pk}/fichier/").content == b"%PDF-1.4 test"
    # Un seul modèle ouvert à la fois
    again = pf.post(url + "modele/", {"fichier": SimpleUploadedFile("m.pdf", b"%PDF", content_type="application/pdf")}, format="multipart")
    assert again.status_code == 400
    # L'école le voit dans ses demandes
    login(users["directeur"])
    assert [x["statut"] for x in client.get("/api/v1/bulletin-demandes/").json()] == ["en_cours"]
    # La présentation appliquée clôt le modèle déposé
    s = pf.patch(url, {"presentation": {"groupes": [{"nom": "Lettres", "matieres": ["fr"]}]}}, format="json").json()
    d.refresh_from_db()
    assert d.statut == "validee" and d.proposition["groupes"][0]["nom"] == "Lettres" and s["demande"] is None
    # Une demande venue de l'école, elle, reste à valider par l'école
    DemandeBulletin.objects.create(etablissement_id=etab, cursus=cur, statut="envoyee", fichier=b"%PDF", fichier_nom="m.pdf", fichier_type="application/pdf",
                                   par=users["directeur"])
    pf.patch(url, {"presentation": {}}, format="json")
    assert pf.get(url).json()["demande"]["statut"] == "envoyee"


def test_only_platform_admins_reach_it(world, users, login, client):  # noqa: F811
    etab = users["directeur"].etablissement_id
    cur = Cursus.all_objects.filter(etablissement_id=etab).first()
    login(users["directeur"])
    assert client.get(f"/api/v1/plateforme/etablissements/{etab}/cursus/{cur.pk}/bulletin/").status_code in (401, 403)
    assert client.patch(f"/api/v1/plateforme/etablissements/{etab}/cursus/{cur.pk}/bulletin/", {"presentation": {}}, format="json").status_code in (401, 403)


def test_unknown_school_or_cursus(pf, world, users):  # noqa: F811
    etab = users["directeur"].etablissement_id
    cur = Cursus.all_objects.filter(etablissement_id=etab).first()
    assert pf.get(f"/api/v1/plateforme/etablissements/99999/cursus/{cur.pk}/bulletin/").status_code == 404
    assert pf.get(f"/api/v1/plateforme/etablissements/{etab}/cursus/99999/bulletin/").status_code == 404
