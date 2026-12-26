"""Qui peut gérer quel compte de l'école : créer, modifier, changer de rôle, réinitialiser le mot de passe, désactiver.

Réinitialiser un mot de passe, corriger une adresse e-mail ou donner un rôle revient à pouvoir prendre la place de la personne. D'où deux règles :
- les comptes de la direction et du fondateur ne sont gérés que par le fondateur (l'administrateur de la plateforme les dépanne depuis son portail) ;
- personne ne gère un compte, ni ne donne un rôle, qui a des droits sensibles que lui-même n'a pas (argent, notes de l'école, réglages, rôles…).
Les droits du travail quotidien (faire l'appel, remplir le cahier de textes…) ne comptent pas : le secrétariat crée donc les enseignants et les éducateurs.
Dans une école sans fondateur actif, le directeur à qui l'école confie les rôles en tient lieu.
"""
from apps.core.permissions import DEFAULT_PERMS, LOCKED_ROLES, PERM_CATALOG, perms_for

DIRECTION = ("directeur", "fondateur")
QUOTIDIEN = {"appel", "justifs", "discipline", "conduite", "educateurs.write", "cahier.write", "devoirs.write", "devoirs.read", "stats.academic", "stats.vie"}
COMPRIS = {"settings": "settings.tech", "journal": "journal.sys"}   # un droit large comprend sa version limitée
LIBELLES = {p: label for p, _g, label in PERM_CATALOG}

REFUS_DIRECTION = ("Seul le fondateur gère les comptes de la direction et du fondateur. En cas d’accès perdu : « Mot de passe oublié » sur la page de "
                   "connexion, ou l’administrateur de la plateforme.")


def is_chief(actor) -> bool:
    """Fondateur, ou directeur qui gère les rôles dans une école sans fondateur actif."""
    if actor.role == "fondateur":
        return True
    if actor.role != "directeur" or "roles.manage" not in perms_for(actor):
        return False
    if not hasattr(actor, "_sans_fondateur"):
        from .models import User
        actor._sans_fondateur = not User.all_objects.filter(etablissement_id=actor.etablissement_id, role="fondateur", is_active=True).exists()
    return actor._sans_fondateur


def _refusal(actor, base: str, perms: set[str]) -> str | None:
    if is_chief(actor) or base in LOCKED_ROLES:
        return None
    if base in DIRECTION:
        return REFUS_DIRECTION
    held = perms_for(actor)
    held = held | {COMPRIS[p] for p in held if p in COMPRIS}
    over = perms - QUOTIDIEN - held
    if not over:
        return None
    names = ", ".join(LIBELLES.get(p, p).lower() for p in sorted(over)[:3]) + ("…" if len(over) > 3 else "")
    return f"Ce rôle a des droits que vous n’avez pas ({names}) : seul le fondateur, ou une personne qui a ces droits, gère ce compte."


def refusal_for(actor, user) -> str | None:
    """Raison pour laquelle `actor` ne peut pas gérer ce compte (None : il peut). Chacun garde la main sur le sien."""
    return None if user.pk == actor.pk else _refusal(actor, user.role, perms_for(user))


def refusal_for_role(actor, base: str, ref=None) -> str | None:
    """Raison pour laquelle `actor` ne peut pas donner ce rôle (None : il peut)."""
    return _refusal(actor, base, set(ref.perms) if ref is not None else set(DEFAULT_PERMS.get(base, set())))
