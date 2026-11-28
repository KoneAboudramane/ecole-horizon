"""Présentation du bulletin choisie par l'école : groupes de matières avec leur total, colonnes masquées ou renommées,
blocs retirés, titre, signataires, ligne d'en-tête et texte de bas de page. Un réglage vide donne le bulletin habituel."""
import pytest
from reportlab.platypus import Paragraph, Table

from apps.academics.models import SchoolSettings, Term
from apps.grades import bulletin_config as bc
from apps.grades import bulletin_pdf, calc
from apps.grades.models import Evaluation, Grade
from apps.students.models import Student

from .test_grades import world  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db
CODES = {"fr", "ma", "an", "svt"}


def test_empty_setting_is_the_usual_bulletin():
    b = bc.normalize({})
    assert b["groupes"] == [] and all(c["on"] and not c["titre"] for c in b["colonnes"].values())
    assert all(b["blocs"].values()) and b["enseignant"] and b["signatures"] == ["", "", ""]
    assert bc.normalize("n'importe quoi") == b                       # réglage abîmé : bulletin habituel


def test_validation_explains_the_mistakes():
    ok = bc.validate({"groupes": [{"nom": "Lettres", "matieres": ["fr", "an"]}, {"nom": "Sciences", "matieres": ["ma"]}]}, CODES)
    assert [g["nom"] for g in ok["groupes"]] == ["Lettres", "Sciences"]
    for bad, msg in [
        ({"groupes": [{"nom": "Lettres", "matieres": ["xx"]}]}, "Matière inconnue"),
        ({"groupes": [{"nom": "A", "matieres": ["fr"]}, {"nom": "B", "matieres": ["fr"]}]}, "un seul groupe"),
        ({"groupes": [{"nom": "Lettres", "matieres": []}, {"nom": "lettres", "matieres": []}]}, "Deux groupes"),
        ({"groupes": [{"nom": " ", "matieres": []}]}, "a un nom"),
        ({"couleur": "rouge"}, "inconnu"),
        ({"colonnes": {"bonus": {"on": True}}}, "Colonne"),
        ({"titre": "x" * 200}, "trop long"),
    ]:
        with pytest.raises(ValueError, match=msg):
            bc.validate(bad, CODES)
    # la matière reste toujours affichée
    assert bc.validate({"colonnes": {"matiere": {"on": False}}}, CODES)["colonnes"]["matiere"]["on"] is True


def test_groups_order_the_rows_and_total_each_group():
    rows = [{"s": c, "moy": m, "coef": k} for c, m, k in [("an", 12, 2), ("fr", 10, 3), ("ma", 16, 4), ("svt", None, 2)]]
    cfg = bc.normalize({"groupes": [{"nom": "Lettres", "matieres": ["fr", "an"]}, {"nom": "Sciences", "matieres": ["ma"]}]})
    out = bc.ordered_rows(rows, lambda r: r["s"], cfg)
    assert [(k, v if k == "groupe" else v[0] if k == "total" else v["s"]) for k, v in out] == [
        ("groupe", "Lettres"), ("matiere", "fr"), ("matiere", "an"), ("total", "Lettres"),
        ("groupe", "Sciences"), ("matiere", "ma"), ("total", "Sciences"),
        ("groupe", None), ("matiere", "svt"), ("total", None)]                     # sans groupe : « Autres matières »
    t = bc.group_total([rows[1], rows[0]])
    assert t == {"coef": 5, "points": 54, "moy": pytest.approx(10.8)}             # (10×3 + 12×2) / 5
    assert bc.group_total([rows[3]]) == {"coef": 2, "points": None, "moy": None}  # matière sans note
    assert len(bc.ordered_rows(rows, lambda r: r["s"], dict(cfg, sous_totaux=False))) == 7
    assert bc.ordered_rows(rows, lambda r: r["s"], bc.normalize({})) == [("matiere", r) for r in rows]


def _texts(cfg, w, tpl="classique"):
    """Textes de tous les tableaux du bulletin PDF de l'élève A."""
    captured = []
    real = Table.__init__

    def flat(c):
        if isinstance(c, list):
            for x in c:
                yield from flat(x)
        elif isinstance(c, Paragraph):
            yield c.text
        elif c:
            yield str(c)

    def spy(self, data, *a, **kw):
        captured.extend(t for row in data for t in flat(row))
        real(self, data, *a, **kw)

    stats = calc.compute_class(w["c"], w["T1"], only_published=True)
    Table.__init__ = spy
    try:
        pdf = bulletin_pdf.build_bulletins_pdf([Student.objects.get(pk=w["A"].pk)], w["T1"], stats, cfg, only_published=True, tpl=tpl, verify_base="http://x/")
    finally:
        Table.__init__ = real
    assert pdf.startswith(b"%PDF")
    return captured


@pytest.fixture
def notes(world):  # noqa: F811
    for sb, v in ((world["fr"], 10), (world["ma"], 16)):
        ev = Evaluation.objects.create(school_class=world["c"], subject=sb, term=world["T1"], type="devoir", title="D1", date=world["T1"].start, published=True)
        Grade.objects.create(evaluation=ev, student=world["A"], value=v)
    return world


def test_pdf_follows_the_school_presentation(notes):
    cfg = SchoolSettings.load()
    usual = _texts(cfg, notes)
    assert "Moy. classe" in usual and "Le directeur" in usual and not any("Total" in t for t in usual)

    cfg.bulletin = bc.validate({
        "groupes": [{"nom": "Lettres", "matieres": ["fr", "an"]}, {"nom": "Sciences", "matieres": ["ma"]}],
        "colonnes": {"cmoy": {"on": False}, "rang": {"on": False}, "matiere": {"titre": "Disciplines"}, "points": {"titre": "Moy × Coef"}},
        "titre": "BULLETIN DU {periode}", "ligne_entete": "Ministère de l’Éducation nationale",
        "signatures": ["", "Le directeur des études", ""], "pied": "Bulletin à conserver précieusement.",
        "blocs": {"assiduite": False},
    }, {s for s in CODES})
    cfg.save()
    t = _texts(SchoolSettings.load(), notes)
    assert "Disciplines" in t and "Moy × Coef" in t and "Moy. classe" not in t and "Rang" in t   # « Rang » reste dans les résultats
    assert "Lettres" in t and "Sciences" in t and "Autres matières" in t
    assert "Total Sciences" in t and "Total Lettres" in t
    assert "Le directeur des études" in t and "Le directeur" not in t and "Le professeur principal" in t
    assert "Ministère de l’Éducation nationale" in t
    assert "ASSIDUITÉ" not in t and "APPRÉCIATION DU CONSEIL DE CLASSE" in t
    # moyenne du groupe Sciences : les maths seules (16)
    i = t.index("Total Sciences")
    assert "16,00" in t[i:i + 6]
    for tpl in ("moderne", "compact"):
        assert "Total Lettres" in _texts(SchoolSettings.load(), notes, tpl)
    cfg = SchoolSettings.load()
    cfg.bulletin = dict(cfg.bulletin, autres="Matières facultatives")
    t = _texts(cfg, notes)
    assert "Matières facultatives" in t and "Total Matières facultatives" in t and "Autres matières" not in t


def test_title_replaces_the_usual_one(notes):
    from reportlab.platypus import SimpleDocTemplate
    cfg = SchoolSettings.load()
    cfg.bulletin = {"titre": "RELEVÉ DE NOTES · {periode}", "pied": "Bulletin à conserver précieusement."}
    seen = []
    real = SimpleDocTemplate.build

    def spy(self, story, *a, **kw):
        for f in story:
            seen.extend(getattr(x, "text", "") for x in (getattr(f, "_content", None) or [f]))
        return real(self, story, *a, **kw)

    SimpleDocTemplate.build = spy
    try:
        bulletin_pdf.build_bulletins_pdf([Student.objects.get(pk=notes["A"].pk)], notes["T1"], calc.compute_class(notes["c"], notes["T1"], only_published=True), cfg,
                                         only_published=True, tpl="classique", verify_base="http://x/")
    finally:
        SimpleDocTemplate.build = real
    assert f"RELEVÉ DE NOTES · {notes['T1'].label}" in seen and not any(s.startswith("BULLETIN DE NOTES") for s in seen)
    assert "Bulletin à conserver précieusement." in seen


def test_school_saves_its_presentation(world, users, login, client):  # noqa: F811
    login(users["directeur"])
    r = client.patch("/api/v1/settings/", {"bulletin": {"groupes": [{"nom": "Lettres", "matieres": ["fr"]}], "pied": "Merci"}}, format="json")
    assert r.status_code == 200, r.content
    b = r.json()["bulletin"]
    assert b["groupes"] == [{"nom": "Lettres", "matieres": ["fr"]}] and b["pied"] == "Merci" and b["colonnes"]["coef"]["on"] is True
    r = client.patch("/api/v1/settings/", {"bulletin": {"groupes": [{"nom": "Lettres", "matieres": ["zz"]}]}}, format="json")
    assert r.status_code == 400 and "Matière inconnue" in str(r.json())
    assert client.get(f"/api/v1/students/{world['A'].pk}/bulletin.pdf?term=T1").status_code == 200
    assert Term.objects.filter(code="T1").exists()


def test_trial_pdf_saves_nothing(world, users, login, client):  # noqa: F811
    url = f"/api/v1/students/{world['A'].pk}/bulletin-essai.pdf?term=T1"
    body = {"bulletin": {"groupes": [{"nom": "Lettres", "matieres": ["fr"]}]}, "template": "moderne"}
    login(users["enseignant"])
    assert client.post(url, body, format="json").status_code == 403          # réservé à qui règle les paramètres
    login(users["directeur"])
    r = client.post(url, body, format="json")
    assert r.status_code == 200 and r["Content-Type"] == "application/pdf" and r.content.startswith(b"%PDF")
    assert SchoolSettings.load().bulletin == {}                               # rien n'est enregistré
    r = client.post(url, {"bulletin": {"groupes": [{"nom": "X", "matieres": ["zz"]}]}}, format="json")
    assert r.status_code == 400 and "Matière inconnue" in str(r.json())


def _png(w=120, h=60, color=(200, 30, 30)):
    import base64
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def test_images_are_checked():
    from apps.grades import bulletin_images as bi
    out = bi.validate({"banniere": _png(), "tampon": _png(80, 80)}, {})
    assert set(out) == {"banniere", "tampon"}
    assert bi.validate({"tampon": ""}, out) == {"banniere": out["banniere"]}            # "" retire l'image
    for bad, msg in [({"logo": _png()}, "inconnue"), ({"banniere": "data:image/gif;base64,AAAA"}, "PNG, JPEG ou WebP"),
                     ({"banniere": "data:image/png;base64,AAAA"}, "illisible"), ({"signature": _png(10, 10)}, "trop petite"),
                     ({"signature": "data:image/png;base64," + "A" * 300_000}, "trop lourde")]:
        with pytest.raises(ValueError, match=msg):
            bi.validate(bad, {})
    assert bi.reader("data:image/png;base64,AAAA") is None                               # image abîmée : omise, jamais d'erreur


def test_school_adds_images_and_they_reach_the_pdf(notes, users, login, client):
    login(users["enseignant"])
    assert client.patch("/api/v1/settings/bulletin-images/", {"banniere": _png()}, format="json").status_code == 403
    login(users["directeur"])
    r = client.patch("/api/v1/settings/bulletin-images/", {k: _png(200, 80, (40 * i, 90, 160)) for i, k in enumerate(("banniere", "filigrane", "signature", "tampon"))}, format="json")
    assert r.status_code == 200 and len(r.json()) == 4
    assert client.get("/api/v1/settings/").json()["bulletin_images_set"] == ["banniere", "filigrane", "signature", "tampon"]
    assert client.patch("/api/v1/settings/bulletin-images/", {"banniere": "x"}, format="json").status_code == 400
    cfg = SchoolSettings.load()
    cfg.bulletin = bc.validate({"cadre": "double"}, CODES)
    st = Student.objects.get(pk=notes["A"].pk)
    for tpl in ("classique", "moderne", "compact"):
        pdf = bulletin_pdf.build_bulletins_pdf([st], notes["T1"], calc.compute_class(notes["c"], notes["T1"], only_published=True), cfg,
                                               only_published=True, tpl=tpl, verify_base="http://x/")
        assert pdf.count(b"/Subtype /Image") >= 4, tpl                                    # bannière, filigrane, signature, tampon
    t = _texts(cfg, notes)
    assert "République de Côte d’Ivoire" not in t                                        # la bannière remplace l'en-tête
    assert client.get("/api/v1/settings/bulletin-images/").status_code == 200
    login(notes["A"].parent.user, "secret1")
    assert len(client.get("/api/v1/settings/bulletin-images/").json()) == 4               # les familles voient le bulletin complet
    with pytest.raises(ValueError, match="Cadre"):
        bc.validate({"cadre": "fleurs"}, CODES)
