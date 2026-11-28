"""Modèles de bulletin programmés sur mesure pour une école, quand les réglages (bulletin_config, bulletin_images) ne suffisent pas.

Règles :
- un modèle est un fichier de ce dossier, écrit par l'équipe de la plateforme et livré par GitHub ; une école n'envoie
  jamais de code (seulement son modèle en photo ou PDF, voir apps.grades.demandes) ;
- il est attribué à une école (et à un cursus) depuis le portail de la plateforme (`SchoolSettings.modele_sur_mesure`) ;
- il reçoit des données déjà calculées (`Donnees`) et ne fait que les dessiner : moyennes, rangs, conduite et décisions
  restent ceux de l'application ;
- la vérification par QR code, la mention « provisoire », le filigrane, le cadre et le pied de page sont ajoutés par
  bulletin_pdf, pour tous les modèles : un modèle ne peut pas les retirer.

Ajouter un modèle : copier `exemple_tableau_simple.py`, changer le code et le dessin, l'importer en bas de ce fichier,
écrire son test (apps/grades/tests/test_modeles_sur_mesure.py), puis l'attribuer à l'école depuis le portail."""
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class Modele:
    code: str
    nom: str
    description: str
    dessiner: Callable[["Donnees"], list]


MODELES: dict[str, Modele] = {}


def modele(code: str, nom: str, description: str = ""):
    """Décorateur : enregistre la fonction de dessin d'un modèle (elle reçoit `Donnees`, renvoie une liste d'éléments ReportLab)."""
    def deco(fn):
        MODELES[code] = Modele(code, nom, description, fn)
        return fn
    return deco


def get(code: str | None) -> Modele | None:
    return MODELES.get(code or "")


def choix() -> list[dict]:
    return [{"code": m.code, "nom": m.nom, "description": m.description} for m in sorted(MODELES.values(), key=lambda m: m.nom)]


@dataclass
class Donnees:
    """Tout ce qu'un modèle peut afficher pour un élève, déjà calculé."""

    eleve: Any                      # Student (avec sa classe de l'année)
    periode: Any                    # Term
    resultats: dict | None          # calc.compute_class(...)["results"][élève] : matières, moyenne, rang, conduite
    classe: dict                    # effectif, moyenne, plus forte et plus faible moyenne de la classe
    annuel: dict | None             # bilan de l'année (dernière période), sinon None
    reglages: Any                   # SchoolSettings (nom, adresse, logo, seuils, en-tête…)
    presentation: dict              # bulletin_config.normalize(...) : groupes, colonnes, titres choisis par l'école
    langue: Any                     # bulletin_i18n.Lang : textes, nombres, rangs et écriture (arabe compris)
    ecole: str                      # nom de l'école dans la langue du cursus
    matieres: dict                  # pk -> Subject
    enseignants: dict               # pk de matière -> nom de l'enseignant
    appreciations: dict             # pk de matière -> appréciation
    absences: dict                  # {"absences", "justifiees", "retards"}
    conseil: str                    # appréciation du conseil de classe
    decision: Any = None            # Decision de fin d'année (dernière période), sinon None
    extra: dict = field(default_factory=dict)


def donnees(student, term, stats, cfg, *, annual, L, school_name, teachers, subjects) -> Donnees:
    from apps.attendance.models import Absence

    from .. import bulletin_config
    from ..models import Appreciation, CouncilComment, Decision
    res = stats["results"].get(student.pk)
    ab = Absence.objects.filter(student=student, date__gte=term.start, date__lte=term.end)
    cc = CouncilComment.objects.filter(student=student, term=term).first()
    return Donnees(
        eleve=student, periode=term, resultats=res, classe={k: stats.get(k) for k in ("effectif", "avg", "max", "min")},
        annuel=annual["results"].get(student.pk) if annual else None, reglages=cfg, presentation=bulletin_config.normalize(cfg.bulletin),
        langue=L, ecole=school_name, matieres=subjects, enseignants=teachers,
        appreciations=dict(Appreciation.objects.filter(student=student, term=term).values_list("subject_id", "text")),
        absences={"absences": ab.filter(status="A").count(), "justifiees": ab.filter(status="A", justif="acceptee").count(), "retards": ab.filter(status="R").count()},
        conseil=cc.text if cc else "", decision=Decision.objects.filter(student=student, year=term.year).first() if annual else None)


from . import exemple_tableau_simple  # noqa: E402,F401  (enregistrement des modèles)
