"""Modèle sur mesure d'exemple : en-tête officiel centré, un seul tableau (matière, coefficient, moyenne, points,
appréciation), totaux par groupe si l'école en a, résultats sur une ligne, décision et signatures.
Il sert aussi de point de départ pour écrire le modèle d'une école : copier ce fichier, changer le code et le dessin."""
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import Spacer

from .. import bulletin_config, calc
from . import Donnees, modele

BASE = ParagraphStyle("ts-base", fontName="Helvetica", fontSize=9, leading=11.5)
PETIT = ParagraphStyle("ts-petit", parent=BASE, fontSize=7.5, leading=9.5, textColor=colors.HexColor("#444444"))
GRAS = ParagraphStyle("ts-gras", parent=BASE, fontName="Helvetica-Bold")
TITRE = ParagraphStyle("ts-titre", parent=GRAS, fontSize=14, leading=18, alignment=TA_CENTER)


@modele("tableau_simple", "Tableau simple (exemple)", "En-tête officiel centré, un seul tableau de notes, résultats sur une ligne.")
def dessiner(d: Donnees) -> list:
    L, cfg, B, res = d.langue, d.reglages, d.presentation, d.resultats
    out = []
    # En-tête officiel centré : ligne libre, pays, devise, puis le nom de l'école
    for x, st in ((B["ligne_entete"], PETIT), (cfg.entete_pays.strip(), PETIT), (cfg.entete_devise.strip(), PETIT)):
        if x:
            out.append(L.p(x, st, align="center", italic=st is PETIT and x == cfg.entete_devise.strip()))
    out += [Spacer(1, 2 * mm), L.p(d.ecole, GRAS, align="center", size=12), Spacer(1, 3 * mm)]
    titre = B["titre"].replace("{periode}", d.periode.label) if B["titre"] else L.t("title", t=d.periode.label.upper() if L.code != "ar" else d.periode.label)
    out += [L.p(titre, TITRE, align="center"), Spacer(1, 3 * mm)]
    e = d.eleve
    out += [L.p(f"{e.nom} {e.prenoms} · {L.t('matricule', m=e.matricule)} · {L.t('classe', c=e.school_class.name, n=d.classe['effectif'])}", BASE),
            Spacer(1, 3 * mm)]

    # Tableau des notes (groupes de l'école respectés)
    h = L.L["h"]
    rows = [[L.p(x, GRAS) for x in (h[0], h[1], h[4], h[5], h[8])]]
    styles = [("GRID", (0, 0), (-1, -1), 0.5, colors.black), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e6e6e6")), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]
    for kind, r in bulletin_config.ordered_rows(res["subjects"] if res else [], lambda x: d.matieres[x["subject"]].code, B):
        n = len(rows)
        if kind == "groupe":
            cell = [L.p(r or B["autres"] or L.t("autres"), GRAS)]
            rows.append(["", "", "", ""] + cell if L.rtl else cell + ["", "", "", ""])
            styles += [("SPAN", (0, n), (-1, n)), ("BACKGROUND", (0, n), (-1, n), colors.HexColor("#f0f0f0"))]
        elif kind == "total":
            nom, grp = r
            t = bulletin_config.group_total(grp)
            rows.append([L.p(L.t("total", g=nom or B["autres"] or L.t("autres")), GRAS), L.p(str(t["coef"]), GRAS), L.p(L.num(t["moy"]), GRAS), L.p(L.num(t["points"], 1), GRAS), ""])
        else:
            pts = None if r["moy"] is None else r["moy"] * r["coef"]
            rows.append([L.p(d.matieres[r["subject"]].name, BASE), L.p(str(r["coef"]), BASE), L.p(L.num(r["moy"]), GRAS), L.p(L.num(pts, 1), BASE),
                         L.p(d.appreciations.get(r["subject"]) or "—", PETIT, width=62 * mm)])
    cd = res.get("conduite") if res else None   # la conduite, quand elle est publiée (et si elle compte, dans la moyenne)
    if cd:
        rows.append([L.p(L.t("conduite"), BASE), L.p(str(cd["coef"]) if cd["in_average"] else "—", BASE), L.p(L.num(cd["note"]), GRAS),
                     L.p(L.num(cd["note"] * cd["coef"], 1) if cd["in_average"] else "—", BASE),
                     L.p(L.t("sur", m=L.num(cd["max"])) + ("" if cd["in_average"] else L.t("hors")), PETIT)])
    out += [L.table(rows, [58 * mm, 16 * mm, 24 * mm, 26 * mm, 66 * mm], styles, repeatRows=1), Spacer(1, 4 * mm)]

    # Résultats, assiduité, conseil, décision
    moy, rang = (res["moyenne"], res["rang"]) if res else (None, None)
    out.append(L.p(f"{L.t('moygen')} : {L.num(moy)} / 20 · {L.t('rang')} : {L.rang(rang, d.classe['effectif'])} · "
                   f"{L.t('mention')} : {L.mention(calc.mention(moy, cfg.seuils))}", GRAS))
    a = d.absences
    out.append(L.p(L.t("absences", a=a["absences"], j=a["justifiees"], r=a["retards"]), BASE))
    if d.conseil:
        out.append(L.p(f"{L.t('conseil')} : {d.conseil}", BASE, width=190 * mm))
    if d.decision:
        out.append(L.p(L.t("decision") + L.decision(d.decision.value), GRAS))
    sg = B["signatures"]
    out += [Spacer(1, 8 * mm),
            L.table([[L.p(sg[0] or L.t("pp"), PETIT), L.p(sg[1] or L.t("dir"), PETIT), L.p(sg[2] or L.t("parent"), PETIT)]], [63 * mm, 64 * mm, 63 * mm],
                    [("LINEABOVE", (0, 0), (-1, 0), 0.5, colors.HexColor("#888888"))], rowHeights=[18 * mm])]
    if B["pied"]:
        out.append(L.p(B["pied"], PETIT, align="center"))
    return out
