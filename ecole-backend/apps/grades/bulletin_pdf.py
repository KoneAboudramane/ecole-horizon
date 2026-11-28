"""Bulletin trimestriel en PDF (trois modèles) avec QR code de vérification signé, dans la langue du cursus (voir bulletin_i18n)."""
import io

from django.core import signing
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from apps.academics.models import Subject, TeachingAssignment
from apps.attendance.models import Absence
from apps.core.pdfutil import hue_color, logo_reader

from . import bulletin_config, bulletin_images, calc, modeles_sur_mesure
from .bulletin_i18n import Lang
from .models import Appreciation, CouncilComment, Decision

SALT = "bulletin-v1"
TEMPLATES = ("classique", "moderne", "compact")


# ---------- QR de vérification ----------
def make_token(student_id: int, term_id: int, moyenne, rang, annual: dict | None = None) -> str:
    """Jeton signé : si les notes publiées changent, la page de vérification le signale. Dernière période : la moyenne et le rang annuels aussi."""
    d = {"s": student_id, "t": term_id, "m": None if moyenne is None else round(moyenne, 2), "r": rang}
    if annual and annual.get("moyenne") is not None:
        d.update(a=round(annual["moyenne"], 2), ar=annual["rang"])
    return signing.dumps(d, salt=SALT, compress=True)


def read_token(token: str) -> dict:
    return signing.loads(token, salt=SALT)


def _qr(url: str, size: float = 24 * mm) -> Drawing:
    w = QrCodeWidget(url, barLevel="M")
    x0, y0, x1, y1 = w.getBounds()
    d = Drawing(size, size, transform=[size / (x1 - x0), 0, 0, size / (y1 - y0), 0, 0])
    d.add(w)
    return d


# ---------- styles par modèle ----------
def _styles(tpl: str, accent):
    serif = tpl == "classique"
    base = "Times-Roman" if serif else "Helvetica"
    bold = "Times-Bold" if serif else "Helvetica-Bold"
    sz = 8 if tpl == "compact" else 9
    S = {
        "body": ParagraphStyle("body", fontName=base, fontSize=sz, leading=sz + 2.5),
        "small": ParagraphStyle("small", fontName=base, fontSize=sz - 1.5, leading=sz, textColor=colors.HexColor("#555555")),
        "bold": ParagraphStyle("bold", fontName=bold, fontSize=sz, leading=sz + 2.5),
        "num": ParagraphStyle("num", fontName=base, fontSize=sz, leading=sz + 2.5, alignment=TA_RIGHT),
        "numb": ParagraphStyle("numb", fontName=bold, fontSize=sz, leading=sz + 2.5, alignment=TA_RIGHT),
        "ctr": ParagraphStyle("ctr", fontName=base, fontSize=sz, leading=sz + 2.5, alignment=TA_CENTER),
        "th": ParagraphStyle("th", fontName=bold, fontSize=sz - 1.5, leading=sz,  textColor=colors.white if tpl == "moderne" else colors.black),
        "title": ParagraphStyle("title", fontName=bold, fontSize={"classique": 15, "moderne": 14, "compact": 11}[tpl], leading=18, alignment=TA_CENTER if tpl == "classique" else 0,
                                textColor=accent if tpl != "classique" else colors.black),
        "name": ParagraphStyle("name", fontName=bold, fontSize=sz + 3, leading=sz + 6),
    }
    return S, base, bold


def _annual_table(an: dict, res: dict | None, cfg, S, tpl: str, accent, L: Lang):
    """Bilan de l'année (bulletin de la dernière période) : moyenne de chaque période et son coefficient, moyenne, rang et mention annuels."""
    ps = res["periodes"] if res else [{"label": t["label"], "coef": t["coef"], "moy": None} for t in an["terms"]]
    moy, rang = (res["moyenne"], res["rang"]) if res else (None, None)
    head = [L.p(f"{p['label']}\n{L.t('coef', c=p['coef'])}", S["small"]) for p in ps] + [L.p(L.t("moyan"), S["small"]), L.p(L.t("rangan"), S["small"]), L.p(L.t("mention"), S["small"])]
    vals = [L.p(L.num(p["moy"]), S["body"]) for p in ps] + [L.p(f"{L.num(moy)} / 20", S["body"], size=12, bold=True),
            L.p(L.rang(rang, an["effectif"]), S["body"], size=12, bold=True), L.p(L.mention(calc.mention(moy, cfg.seuils)), S["body"], bold=True)]
    rest = 190 - 44 - 32 - 34
    title = L.rich([(L.t("bilan"), True), (" · " + L.t("bilan_cls", a=L.num(an["avg"]), b=L.num(an["max"]), c=L.num(an["min"])), False)], S["small"])
    return L.table([[title] + [""] * (len(head) - 1), head, vals], [rest / max(1, len(ps)) * mm] * len(ps) + [44 * mm, 32 * mm, 34 * mm],
                   [("SPAN", (0, 0), (-1, 0)), ("BOX", (0, 0), (-1, -1), 0.8, colors.black if tpl == "classique" else accent),
                    ("LINEAFTER", (0, 1), (-2, -1), 0.4, colors.HexColor("#999999")), ("LINEBELOW", (0, 0), (-1, 0), 0.4, colors.HexColor("#999999")),
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#eef4f0") if tpl != "classique" else colors.white), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")])


def _student_story(student, term, stats, cfg, *, only_published: bool, tpl: str, verify_base: str, teachers: dict, subjects: dict, annual: dict | None = None,
                   L: Lang | None = None, school_name: str = ""):
    L = L or Lang("fr")
    school_name = school_name or cfg.name
    accent = hue_color(cfg.hue)
    S, base, bold = _styles(tpl, accent)
    res = stats["results"].get(student.pk)
    moy = res["moyenne"] if res else None
    rang = res["rang"] if res else None
    eff = stats["effectif"]
    ment = L.mention(calc.mention(moy, cfg.seuils))
    cl = student.school_class
    B = bulletin_config.normalize(cfg.bulletin)   # présentation choisie par l'école (vide : bulletin habituel)
    titre = B["titre"].replace("{periode}", term.label) if B["titre"] else ""
    story = []

    # --- en-tête
    logo = logo_reader(cfg.logo)
    left = []
    if logo:
        left.append(Image(logo, width=15 * mm, height=15 * mm, kind="proportional"))
    ident = [L.p(school_name, S["bold"], bold=True), L.p(" · ".join(x for x in (cfg.address, cfg.phone) if x), S["small"])]
    # En-tête officiel choisi par l'école pour ce cursus (pays, devise) ; une ligne vide est omise
    pays, devise = cfg.entete_pays.strip(), cfg.entete_devise.strip()
    right = [L.p(x, S["small"], align="end", italic=x == devise) for x in (B["ligne_entete"], pays, devise, L.t("year", y=term.year.label)) if x]
    # Bannière de l'école (image) : elle remplace l'en-tête habituel ; le titre du bulletin reste
    imgs = cfg.bulletin_images or {}
    ban = bulletin_images.flowable(imgs.get("banniere"), 190 * mm, 30 * mm)
    head = None if ban else L.table([[left or "", ident, right]], [18 * mm if left else 0.1, 92 * mm, 80 * mm - (0 if left else 0.1)],
                                    [("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)])
    if ban:
        story += [ban, Spacer(1, 3 * mm)]
    if tpl == "moderne" and not ban:
        white = ParagraphStyle("w", parent=S["body"], textColor=colors.white)
        band_t = titre or L.t('band', t=term.label.lower() if L.code == 'fr' else term.label)
        band = L.table([[L.p(school_name, white, size=15, bold=True), L.p(f"{band_t}\n{L.t('band_year', y=term.year.label)}", white, align="end")]],
                       [110 * mm, 80 * mm],
                       [("BACKGROUND", (0, 0), (-1, -1), accent), ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                        ("TOPPADDING", (0, 0), (-1, -1), 10), ("BOTTOMPADDING", (0, 0), (-1, -1), 10), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")])
        story += [band, Spacer(1, 4 * mm)]
        if logo:
            story += [head, Spacer(1, 2 * mm)]
    else:
        if not ban:
            story += [head, Spacer(1, 3 * mm)]
        if tpl == "classique":
            line = Table([[""]], colWidths=[190 * mm], rowHeights=[1])
            line.setStyle(TableStyle([("LINEABOVE", (0, 0), (-1, 0), 1.2, colors.black)]))
            story += [line, Spacer(1, 3 * mm)]
        story += [L.p(titre or L.t("title", t=term.label.upper() if L.code != "ar" else term.label), S["title"], align="center" if tpl == "classique" else None), Spacer(1, 3 * mm)]

    # --- identité
    bd = student.naissance.strftime("%d/%m/%Y")
    idt = L.table([[L.p(f"{student.nom} {student.prenoms}", S["name"], bold=True), L.p(L.t("matricule", m=student.matricule), S["body"]),
                    L.p(L.t("classe", c=cl.name, n=eff), S["body"])],
                   [L.p(L.t("ne", d=bd) + (L.t("lieu", l=student.lieu) if student.lieu else ""), S["body"]), L.p(L.t("sexe", s=L.t(student.sexe) if student.sexe in ("M", "F") else student.sexe), S["body"]), ""]],
                  [80 * mm, 50 * mm, 60 * mm],
                  [("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]
                  + ([("BOX", (0, 0), (-1, -1), 0.8, colors.black)] if tpl == "classique" else [("LINEBELOW", (0, -1), (-1, -1), 0.6, accent)]))
    story += [idt, Spacer(1, 3 * mm)]

    # --- notes par matière
    appr = dict(Appreciation.objects.filter(student=student, term=term).values_list("subject_id", "text"))
    # Colonnes affichées (choix de l'école) : la place des colonnes retirées revient à l'appréciation, sinon à la matière
    base_w = [41, 11, 15, 15, 15, 14, 13, 17, 49]
    vis = [i for i, k in enumerate(bulletin_config.COLONNES) if B["colonnes"][k]["on"]]
    widths = [base_w[i] for i in vis]
    if sum(base_w) - sum(widths):
        widths[vis.index(8) if 8 in vis else 0] += sum(base_w) - sum(widths)
    wa = (widths[vis.index(8)] if 8 in vis else 49) * mm
    heads = [B["colonnes"][k]["titre"] or L.L["h"][i] for i, k in enumerate(bulletin_config.COLONNES)]
    rows = [[L.p(heads[i], S["th"], width=w * mm) for i, w in zip(vis, widths)]]
    extra = []   # styles des lignes de groupe et de total
    name_style = S["bold"] if tpl != "classique" else S["body"]

    def pick(cells):
        return [cells[i] for i in vis]

    for kind, r in bulletin_config.ordered_rows(res["subjects"] if res else [], lambda x: subjects[x["subject"]].code, B):
        n = len(rows)
        if kind == "groupe":
            cell = [L.p(r or B["autres"] or L.t("autres"), S["bold"], bold=True)]
            # ligne fusionnée : le texte doit rester dans la première case, même quand le tableau est mis en miroir (arabe)
            rows.append([""] * (len(vis) - 1) + cell if L.rtl else cell + [""] * (len(vis) - 1))
            extra += [("SPAN", (0, n), (-1, n)), ("BACKGROUND", (0, n), (-1, n), colors.HexColor("#e3e8e5"))]
            continue
        if kind == "total":
            nom, grp = r
            t = bulletin_config.group_total(grp)
            rows.append(pick([L.p(L.t("total", g=nom or B["autres"] or L.t("autres")), S["bold"], bold=True), L.p(str(t["coef"]), S["ctr"], align="center", bold=True), "", "",
                              L.p(L.num(t["moy"]), S["numb"], align="end"), L.p(L.num(t["points"], 1), S["num"], align="end", bold=True), "", "", ""]))
            extra += [("BACKGROUND", (0, n), (-1, n), colors.HexColor("#f3f5f4")), ("LINEABOVE", (0, n), (-1, n), 0.6, colors.HexColor("#888888"))]
            continue
        sb = subjects[r["subject"]]
        pts = None if r["moy"] is None else r["moy"] * r["coef"]
        if tpl == "compact":
            name = L.p(sb.name, S["body"])
        elif B["enseignant"]:
            name = [L.p(sb.name, name_style), L.p(teachers.get(r["subject"], ""), S["small"])]
        else:
            name = L.p(sb.name, name_style)
        rows.append(pick([name,
                          L.p(str(r["coef"]), S["ctr"], align="center"), L.p(L.num(r["mc"]), S["num"], align="end"), L.p(L.num(r["compo"]), S["num"], align="end"),
                          L.p(L.num(r["moy"]), S["numb"], align="end"), L.p(L.num(pts, 1), S["num"], align="end"), L.p(L.rang(r["rang"]), S["ctr"], align="center"),
                          L.p(L.num(r["class_moy"]), S["num"], align="end"), L.p(appr.get(r["subject"]) or "—", S["small"], width=wa)]))
    cd = res.get("conduite") if res else None
    if cd:
        cpts = cd["note"] * cd["coef"] if cd["in_average"] else None
        rows.append(pick([L.p(L.t("conduite"), name_style), L.p(str(cd["coef"]) if cd["in_average"] else "—", S["ctr"], align="center"),
                          L.p("—", S["num"], align="end"), L.p("—", S["num"], align="end"), L.p(L.num(cd["note"]), S["numb"], align="end"), L.p(L.num(cpts, 1), S["num"], align="end"),
                          L.p("—", S["ctr"], align="center"), L.p("—", S["num"], align="end"),
                          L.p(L.t("sur", m=L.num(cd["max"])) + ("" if cd["in_average"] else L.t("hors")), S["small"], width=wa)]))
    ts = [("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3), ("TOPPADDING", (0, 0), (-1, -1), 2 if tpl == "compact" else 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 2 if tpl == "compact" else 3)]
    if tpl == "classique":
        ts += [("GRID", (0, 0), (-1, -1), 0.6, colors.black), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eceeed"))]
    elif tpl == "moderne":
        ts += [("BACKGROUND", (0, 0), (-1, 0), accent), ("LINEBELOW", (0, 1), (-1, -1), 0.4, colors.HexColor("#c9d1cc")), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f7f5")])]
    else:
        ts += [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8efeb")), ("LINEBELOW", (0, 1), (-1, -1), 0.3, colors.HexColor("#c9d1cc"))]
    story += [L.table(rows, [w * mm for w in widths], ts + extra, repeatRows=1), Spacer(1, 3 * mm)]

    # --- résultats
    cm = L.t("cls", a=L.num(stats["avg"]), b=L.num(stats["max"]), c=L.num(stats["min"]))
    sums = L.table([[L.p(L.t("moygen"), S["small"]), L.p(L.t("rang"), S["small"]), L.p(L.t("mention"), S["small"]), L.p(cm, S["small"]) if B["blocs"]["stats"] else ""],
                    [L.p(f"{L.num(moy)} / 20", S["body"], size=13, bold=True), L.p(L.rang(rang, eff), S["body"], size=13, bold=True),
                     L.p(ment, S["body"], size=11, bold=True), ""]], [45 * mm, 35 * mm, 40 * mm, 70 * mm],
                   [("BOX", (0, 0), (-1, -1), 0.8, colors.black if tpl == "classique" else accent), ("LINEAFTER", (0, 0), (2, -1), 0.4, colors.HexColor("#999999")),
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#eef4f0") if tpl != "classique" else colors.white), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")])
    story += [sums, Spacer(1, 3 * mm)]
    an_res = annual["results"].get(student.pk) if annual else None
    if annual:
        story += [KeepTogether([_annual_table(annual, an_res, cfg, S, tpl, accent, L)]), Spacer(1, 3 * mm)]

    # --- assiduité, conseil, décision
    ab = Absence.objects.filter(student=student, date__gte=term.start, date__lte=term.end)
    n_abs, n_ret = ab.filter(status="A").count(), ab.filter(status="R").count()
    n_just = ab.filter(status="A", justif="acceptee").count()
    cc = CouncilComment.objects.filter(student=student, term=term).first()
    # Décision de fin d'année : seulement sur le bulletin de la dernière période (celui qui porte le bilan annuel)
    dec = Decision.objects.filter(student=student, year=term.year).first() if annual else None
    full = 190 * mm
    boxes = []
    if B["blocs"]["assiduite"]:
        boxes += [[L.p(L.t("assid"), S["small"], bold=True)], [L.p(L.t("absences", a=n_abs, j=n_just, r=n_ret), S["body"])]]
    if B["blocs"]["conseil"]:
        boxes += [[L.p(L.t("conseil"), S["small"], bold=True)], [L.p(cc.text if cc and cc.text else "—", S["body"], width=full)]]
    if dec:
        parts = [(L.t("decision"), False), (L.decision(dec.value), True)]
        if an_res and an_res["moyenne"] is not None:
            parts.append((L.t("avecmoy", m=L.num(an_res["moyenne"])), False))
        if dec.comment:
            parts.append((f" · {dec.comment}", False))
        boxes += [[L.p(L.t("fin"), S["small"], bold=True)], [L.rich(parts, S["body"], width=full)]]
    if boxes:
        bt = L.table(boxes, [full], [("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#999999")), ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5)])
        story += [KeepTogether([bt]), Spacer(1, 4 * mm)]

    # --- signatures + QR
    # Titre de chaque signataire, et son nom en dessous : professeur principal de la classe, directeur de l'école
    pp = student.school_class.prof_principal

    def who(title, name, extra=None):
        return [L.p(title, S["small"])] + (extra or []) + ([L.p(name, S["small"], bold=True)] if name else [])

    # Signature scannée et tampon de la direction (images de l'école), côte à côte sous le titre du directeur
    marks = []
    for key, (mw, mh) in (("signature", (34 * mm, 12 * mm)), ("tampon", (16 * mm, 16 * mm))):
        im = bulletin_images.flowable(imgs.get(key), mw, mh)
        if im:
            marks.append(im)
    dir_extra = [Table([marks], style=[("LEFTPADDING", (0, 0), (-1, -1), 0), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")], hAlign="LEFT")] if marks else None

    sg = B["signatures"]   # titres choisis par l'école (vide : titre habituel)
    foot = [L.p(" · ".join(x for x in (school_name, cfg.address, cfg.phone) if x), S["small"], align="center")]
    if B["pied"]:
        foot = [L.p(B["pied"], S["small"], align="center", width=full), Spacer(1, 1 * mm)] + foot
    if B["blocs"]["signatures"]:
        sign = L.table([[who(sg[0] or L.t("pp"), pp.user.name if pp else ""), who(sg[1] or L.t("dir"), cfg.director_name(), dir_extra), who(sg[2] or L.t("parent"), "")]],
                       [55 * mm, 70 * mm, 55 * mm],
                       [("LINEABOVE", (0, 0), (-1, 0), 0.5, colors.HexColor("#888888")), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)],
                       rowHeights=[None if marks else 18 * mm])
        story += [KeepTogether([sign, Spacer(1, 3 * mm)] + foot)]
    else:
        story += [KeepTogether(foot)]
    if only_published and moy is not None:
        url = f"{verify_base.rstrip('/')}/api/v1/public/verify/{make_token(student.pk, term.pk, moy, rang, an_res)}/"
        qr = L.table([[[L.p(L.t("qr_t"), S["small"], bold=True), L.p(L.t("qr_b"), S["small"], width=160 * mm)], _qr(url)]], [160 * mm, 28 * mm],
                     [("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (1, 0), (1, 0), "RIGHT"), ("LEFTPADDING", (0, 0), (-1, -1), 0)])
        story += [Spacer(1, 2 * mm), qr]
    return story


def _custom_story(sm, student, term, stats, cfg, *, only_published: bool, verify_base: str, teachers: dict, subjects: dict, annual: dict | None,
                  L: Lang, school_name: str):
    """Bulletin d'un élève dessiné par un modèle sur mesure ; la vérification par QR code est ajoutée ici, pour tous les modèles."""
    d = modeles_sur_mesure.donnees(student, term, stats, cfg, annual=annual, L=L, school_name=school_name, teachers=teachers, subjects=subjects)
    story = list(sm.dessiner(d))
    moy = d.resultats["moyenne"] if d.resultats else None
    if only_published and moy is not None:
        S, _, _ = _styles("classique", hue_color(cfg.hue))
        url = f"{verify_base.rstrip('/')}/api/v1/public/verify/{make_token(student.pk, term.pk, moy, d.resultats['rang'], d.annuel)}/"
        qr = L.table([[[L.p(L.t("qr_t"), S["small"], bold=True), L.p(L.t("qr_b"), S["small"], width=160 * mm)], _qr(url)]], [160 * mm, 28 * mm],
                     [("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (1, 0), (1, 0), "RIGHT"), ("LEFTPADDING", (0, 0), (-1, -1), 0)])
        story += [Spacer(1, 2 * mm), qr]
    return story


def _page_marks(only_published: bool, school_name: str, accent, L: Lang | None = None, *, watermark=None, cadre: str = "aucun"):
    """Dessous de chaque page : filigrane de l'école (image pâlie), cadre, mention « provisoire » et pied de page."""
    L = L or Lang("fr")

    def draw(c, doc):
        if watermark:
            w, h = bulletin_images.fit(watermark, 130 * mm, 130 * mm)
            c.drawImage(watermark, (A4[0] - w) / 2, (A4[1] - h) / 2, w, h, mask="auto")
        if cadre != "aucun":
            c.saveState()
            c.setStrokeColor(accent)
            c.setLineWidth(1.4)
            c.rect(4 * mm, 4 * mm, A4[0] - 8 * mm, A4[1] - 8 * mm)
            if cadre == "double":
                c.setLineWidth(0.5)
                c.rect(5.6 * mm, 5.6 * mm, A4[0] - 11.2 * mm, A4[1] - 11.2 * mm)
            c.restoreState()
        if not only_published:
            c.saveState()
            c.setFillColor(colors.Color(0.7, 0.3, 0.07, alpha=0.13))
            c.translate(A4[0] / 2, A4[1] / 2)
            c.rotate(40)
            L.draw(c, 0, 0, L.t("prov"), 80, bold=True, anchor="center")
            c.restoreState()
        c.saveState()
        c.setFillColor(colors.HexColor("#777777"))
        if L.rtl:   # pied de page à gauche, dans le sens de lecture
            L.draw(c, 10 * mm, 6 * mm, f"{school_name} · {L.t('page', n=doc.page)}", 7)
        else:
            L.draw(c, A4[0] - 10 * mm, 6 * mm, f"{school_name} · {L.t('page', n=doc.page)}", 7, anchor="right")
        c.restoreState()
    return draw


def build_bulletins_pdf(students, term, stats, cfg, *, only_published: bool, tpl: str, verify_base: str, annual: dict | None = None) -> bytes:
    """Un bulletin par élève, une page chacun (ou plus), dans un même PDF. `annual` (dernière période) : bilan annuel de la classe (`calc.annual_class`).
    Le bulletin est rédigé dans la langue du cursus de la classe (en arabe : de droite à gauche), au nom de l'école dans cette langue."""
    tpl = tpl if tpl in TEMPLATES else "classique"
    cursus = students[0].school_class.cursus if students and students[0].school_class.cursus_id else None
    L = Lang(cursus.langue if cursus else "fr")
    school_name = (cursus.nom_ecole.strip() if cursus else "") or cfg.name
    teachers = {}
    cl_ids = {s.school_class_id for s in students}
    for a in TeachingAssignment.objects.filter(school_class_id__in=cl_ids).select_related("teacher__user"):
        teachers.setdefault(a.subject_id, a.teacher.user.name)
    subjects = {s.pk: s for s in Subject.objects.all()}
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=10 * mm, rightMargin=10 * mm, topMargin=10 * mm, bottomMargin=12 * mm,
                            title=f"{L.t('doc')} {term.label}" if len(students) != 1 else f"{L.t('doc')} {students[0].nom} {students[0].prenoms} {term.label}", author=school_name)
    story = []
    sm = modeles_sur_mesure.get(cfg.modele_sur_mesure)   # modèle programmé pour cette école : il remplace les modèles habituels
    for i, st in enumerate(students):
        if i:
            story.append(PageBreak())
        if sm:
            story += _custom_story(sm, st, term, stats, cfg, only_published=only_published, verify_base=verify_base, teachers=teachers, subjects=subjects,
                                   annual=annual, L=L, school_name=school_name)
        else:
            story += _student_story(st, term, stats, cfg, only_published=only_published, tpl=tpl, verify_base=verify_base, teachers=teachers, subjects=subjects,
                                    annual=annual, L=L, school_name=school_name)
    B = bulletin_config.normalize(cfg.bulletin)
    mark = _page_marks(only_published, school_name, hue_color(cfg.hue), L, cadre=B["cadre"],
                       watermark=bulletin_images.reader((cfg.bulletin_images or {}).get("filigrane"), opacity=0.09))
    doc.build(story, onFirstPage=mark, onLaterPages=mark)
    return buf.getvalue()
