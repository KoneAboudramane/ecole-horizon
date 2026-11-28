"""Modèles de bulletin programmés sur mesure : attribués par la plateforme seulement, dessinés avec les données calculées
par l'application, et toujours vérifiables (QR code ajouté pour tous les modèles)."""
import pytest
from django.core.management import call_command
from reportlab.platypus import Paragraph, Table
from rest_framework.test import APIClient

from apps.academics.models import SchoolSettings
from apps.grades import bulletin_pdf, calc, modeles_sur_mesure
from apps.grades.models import Evaluation, Grade
from apps.students.models import Student

from .test_grades import world  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db


@pytest.fixture
def notes(world):  # noqa: F811
    for sb, v in ((world["fr"], 10), (world["ma"], 16)):
        ev = Evaluation.objects.create(school_class=world["c"], subject=sb, term=world["T1"], type="devoir", title="D1", date=world["T1"].start, published=True)
        Grade.objects.create(evaluation=ev, student=world["A"], value=v)
    return world


def _pdf(w, cfg, published=True):
    texts, real = [], Table.__init__

    def flat(c):
        if isinstance(c, list):
            for x in c:
                yield from flat(x)
        elif isinstance(c, Paragraph):
            yield c.text

    def spy(self, data, *a, **kw):
        texts.extend(t for row in data for t in flat(row))
        real(self, data, *a, **kw)

    Table.__init__ = spy
    try:
        pdf = bulletin_pdf.build_bulletins_pdf([Student.objects.get(pk=w["A"].pk)], w["T1"], calc.compute_class(w["c"], w["T1"], only_published=published), cfg,
                                               only_published=published, tpl="classique", verify_base="http://x/")
    finally:
        Table.__init__ = real
    return pdf, texts


def test_every_model_draws_a_bulletin_with_its_qr_code(notes):
    cfg = SchoolSettings.load()
    cfg.bulletin = {"groupes": [{"nom": "Lettres", "matieres": ["fr"]}], "pied": "Fin"}
    assert modeles_sur_mesure.choix()
    for m in modeles_sur_mesure.choix():
        cfg.modele_sur_mesure = m["code"]
        pdf, texts = _pdf(notes, cfg)
        assert pdf.startswith(b"%PDF"), m["code"]
        assert any("Vérifier l’authenticité" in t for t in texts), m["code"]       # QR de vérification, toujours présent
        assert "Lettres" in texts and any("Total Lettres" in t for t in texts), m["code"]
        _, provisoire = _pdf(notes, cfg, published=False)
        assert not any("Vérifier l’authenticité" in t for t in provisoire)          # pas de QR sur un bulletin provisoire


def test_unknown_or_empty_model_keeps_the_usual_bulletin(notes):
    cfg = SchoolSettings.load()
    _, usual = _pdf(notes, cfg)
    cfg.modele_sur_mesure = "n-existe-pas"
    _, unknown = _pdf(notes, cfg)
    assert usual == unknown and "Moy. classe" in usual


def test_only_the_platform_assigns_a_model(world, users, login, client):  # noqa: F811
    from apps.core.models import DemandeBulletin
    login(users["directeur"])
    r = client.patch("/api/v1/settings/", {"modele_sur_mesure": "tableau_simple"}, format="json")
    assert r.status_code == 200 and SchoolSettings.load().modele_sur_mesure == ""          # ignoré : lecture seule pour l'école
    d = DemandeBulletin.objects.create(etablissement_id=users["directeur"].etablissement_id, fichier=b"%PDF", fichier_nom="m.pdf", fichier_type="application/pdf")
    call_command("create_platform_admin", username="root", name="Root", password="secret1")
    pf = APIClient()
    tok = pf.post("/api/v1/auth/login/", {"ecole": "plateforme", "username": "root", "password": "secret1"}, format="json").data["access"]
    pf.credentials(HTTP_AUTHORIZATION=f"Bearer {tok}")
    det = pf.get(f"/api/v1/plateforme/bulletins/{d.pk}/").json()
    assert {"code": "tableau_simple"}.items() <= det["modeles_sur_mesure"][0].items() and det["modele_sur_mesure"] == ""
    assert pf.patch(f"/api/v1/plateforme/bulletins/{d.pk}/", {"modele_sur_mesure": "inconnu"}, format="json").status_code == 400
    assert pf.patch(f"/api/v1/plateforme/bulletins/{d.pk}/", {"modele_sur_mesure": "tableau_simple", "sur_mesure": True}, format="json").status_code == 200
    s = client.get("/api/v1/settings/").json()
    assert s["modele_sur_mesure"] == "tableau_simple" and s["modele_sur_mesure_nom"] == "Tableau simple (exemple)"
    assert client.get(f"/api/v1/students/{world['A'].pk}/bulletin.pdf?term=T1").status_code == 200
    assert pf.patch(f"/api/v1/plateforme/bulletins/{d.pk}/", {"modele_sur_mesure": ""}, format="json").status_code == 200
    assert SchoolSettings.load().modele_sur_mesure == ""
