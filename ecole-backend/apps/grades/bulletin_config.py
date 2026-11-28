"""Présentation du bulletin choisie par l'école, pour chaque cursus (réglage `SchoolSettings.bulletin`).

Un réglage vide donne le bulletin habituel. L'école peut regrouper les matières (Lettres, Sciences…, avec un total
par groupe), masquer ou renommer les colonnes du tableau des notes, retirer des blocs, changer le titre, les
signataires, et ajouter une ligne d'en-tête et un texte en bas de page. Le calcul des moyennes ne change pas.
Même lecture côté interface : ecole-horizon/src/app/bulletin-config.ts."""

# Colonnes du tableau des notes, dans l'ordre des intitulés de `bulletin_i18n.LABELS[...]["h"]`
COLONNES = ("matiere", "coef", "mc", "compo", "moy", "points", "rang", "cmoy", "appr")
BLOCS = ("stats", "assiduite", "conseil", "signatures")
CADRES = ("aucun", "simple", "double")   # cadre autour de la page
MAX_GROUPES = 10
LIMITES = {"nom": 40, "titre_col": 20, "titre": 70, "ligne_entete": 80, "autres": 40, "signature": 40, "pied": 200}


def _txt(v, n: int) -> str:
    return str(v or "").strip()[:n]


def normalize(raw) -> dict:
    """Réglage complet (valeurs par défaut pour ce qui manque), sans lever d'erreur : sert à dessiner le bulletin."""
    raw = raw if isinstance(raw, dict) else {}
    cols = raw.get("colonnes") if isinstance(raw.get("colonnes"), dict) else {}
    blocs = raw.get("blocs") if isinstance(raw.get("blocs"), dict) else {}
    sig = raw.get("signatures") if isinstance(raw.get("signatures"), list) else []
    groupes = []
    for g in raw.get("groupes") or []:
        if isinstance(g, dict) and _txt(g.get("nom"), LIMITES["nom"]):
            groupes.append({"nom": _txt(g.get("nom"), LIMITES["nom"]), "matieres": [str(m) for m in g.get("matieres") or [] if m]})
    out = {
        "groupes": groupes[:MAX_GROUPES],
        "sous_totaux": raw.get("sous_totaux", True) is not False,
        "autres": _txt(raw.get("autres"), LIMITES["autres"]),
        "colonnes": {},
        "enseignant": raw.get("enseignant", True) is not False,
        "titre": _txt(raw.get("titre"), LIMITES["titre"]),
        "ligne_entete": _txt(raw.get("ligne_entete"), LIMITES["ligne_entete"]),
        "blocs": {b: blocs.get(b, True) is not False for b in BLOCS},
        "signatures": [_txt(sig[i] if i < len(sig) else "", LIMITES["signature"]) for i in range(3)],
        "pied": _txt(raw.get("pied"), LIMITES["pied"]),
        "cadre": raw.get("cadre") if raw.get("cadre") in CADRES else "aucun",
    }
    for k in COLONNES:
        c = cols.get(k) if isinstance(cols.get(k), dict) else {}
        out["colonnes"][k] = {"on": k == "matiere" or c.get("on", True) is not False, "titre": _txt(c.get("titre"), LIMITES["titre_col"])}
    return out


def validate(raw, subject_codes: set[str]) -> dict:
    """Contrôle un réglage envoyé par l'école ; renvoie la version complète à enregistrer. Lève ValueError (message en français)."""
    if not isinstance(raw, dict):
        raise ValueError("Réglage du bulletin invalide.")
    inconnus = set(raw) - {"groupes", "sous_totaux", "autres", "colonnes", "enseignant", "titre", "ligne_entete", "blocs", "signatures", "pied", "cadre"}
    if inconnus:
        raise ValueError(f"Réglage du bulletin inconnu : {', '.join(sorted(inconnus))}.")
    groupes = raw.get("groupes") or []
    if not isinstance(groupes, list) or len(groupes) > MAX_GROUPES:
        raise ValueError(f"Au plus {MAX_GROUPES} groupes de matières.")
    vus, noms = set(), set()
    for g in groupes:
        if not isinstance(g, dict) or not _txt(g.get("nom"), 999):
            raise ValueError("Chaque groupe de matières a un nom.")
        nom = _txt(g.get("nom"), 999)
        if len(nom) > LIMITES["nom"]:
            raise ValueError(f"Le nom du groupe « {nom[:20]}… » est trop long ({LIMITES['nom']} caractères au plus).")
        if nom.lower() in noms:
            raise ValueError(f"Deux groupes s’appellent « {nom} ».")
        noms.add(nom.lower())
        mats = g.get("matieres") or []
        if not isinstance(mats, list):
            raise ValueError("Liste de matières invalide.")
        for m in mats:
            m = str(m)
            if m not in subject_codes:
                raise ValueError(f"Matière inconnue dans le groupe « {nom} » : {m}.")
            if m in vus:
                raise ValueError(f"Une matière ne peut appartenir qu’à un seul groupe ({m}).")
            vus.add(m)
    for champ in ("titre", "ligne_entete", "autres", "pied"):
        if len(str(raw.get(champ) or "").strip()) > LIMITES[champ]:
            raise ValueError(f"Texte trop long : {champ} ({LIMITES[champ]} caractères au plus).")
    cols = raw.get("colonnes") or {}
    if not isinstance(cols, dict) or set(cols) - set(COLONNES):
        raise ValueError("Colonne du bulletin inconnue.")
    for k, c in cols.items():
        if not isinstance(c, dict) or len(str(c.get("titre") or "").strip()) > LIMITES["titre_col"]:
            raise ValueError(f"Titre de colonne trop long ({LIMITES['titre_col']} caractères au plus).")
    if any(len(str(x or "").strip()) > LIMITES["signature"] for x in (raw.get("signatures") or [])):
        raise ValueError(f"Titre de signataire trop long ({LIMITES['signature']} caractères au plus).")
    if raw.get("cadre", "aucun") not in CADRES:
        raise ValueError("Cadre du bulletin inconnu.")
    if not isinstance(raw.get("blocs") or {}, dict) or set(raw.get("blocs") or {}) - set(BLOCS):
        raise ValueError("Bloc du bulletin inconnu.")
    return normalize(raw)


def ordered_rows(subject_rows: list[dict], code_of, cfg: dict) -> list[tuple[str, object]]:
    """Lignes du tableau des notes dans l'ordre du bulletin : ("groupe", nom), ("matiere", ligne), ("total", (nom, lignes)).
    Sans groupe : les matières seules, dans l'ordre habituel. Les matières sans groupe vont dans « Autres matières »."""
    if not cfg["groupes"]:
        return [("matiere", r) for r in subject_rows]
    by_code = {code_of(r): r for r in subject_rows}
    out, pris = [], set()
    for g in cfg["groupes"]:
        rows = [by_code[c] for c in g["matieres"] if c in by_code]
        pris.update(g["matieres"])
        if rows:
            out += [("groupe", g["nom"])] + [("matiere", r) for r in rows]
            if cfg["sous_totaux"]:
                out.append(("total", (g["nom"], rows)))
    rest = [r for r in subject_rows if code_of(r) not in pris]
    if rest:
        out += [("groupe", None)] + [("matiere", r) for r in rest]
        if cfg["sous_totaux"]:
            out.append(("total", (None, rest)))
    return out


def group_total(rows: list[dict], moy=lambda r: r["moy"], coef=lambda r: r["coef"]) -> dict:
    """Total d'un groupe : somme des coefficients, points obtenus et moyenne du groupe (sur les matières notées, comme la moyenne générale)."""
    notees = [r for r in rows if moy(r) is not None]
    tc = sum(coef(r) for r in notees)
    pts = sum(moy(r) * coef(r) for r in notees)
    return {"coef": sum(coef(r) for r in rows), "points": pts if notees else None, "moy": pts / tc if tc else None}
