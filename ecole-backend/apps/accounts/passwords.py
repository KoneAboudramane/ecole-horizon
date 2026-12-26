import re
import secrets
from functools import lru_cache

from rest_framework import serializers

MIN_FAMILLE = 6      # parents et élèves : court, mais jamais un mot de passe évident
MIN_PERSONNEL = 8    # personnel de l'école et administrateurs de la plateforme
_ALPHABET = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789"  # sans caractères ambigus (0/O, 1/l/I)
TROP_SIMPLE = "Ce mot de passe est trop facile à deviner : choisissez-en un autre."


def temp_password(length: int = 8) -> str:
    """Mot de passe provisoire lisible, remis une seule fois à la personne ; elle devra le changer."""
    return "".join(secrets.choice(_ALPHABET) for _ in range(length))


def temp_pin(length: int = 6) -> str:
    """Code provisoire de chiffres, pour les familles et les élèves : facile à recopier depuis la fiche d'accès, à changer à la première connexion."""
    return "".join(secrets.choice("0123456789") for _ in range(length))


def min_length(user=None) -> int:
    return MIN_FAMILLE if user is not None and user.role in ("parent", "eleve") else MIN_PERSONNEL


@lru_cache(maxsize=1)
def _common() -> frozenset[str]:
    """Les 20 000 mots de passe les plus utilisés dans le monde (liste fournie par Django)."""
    from django.contrib.auth.password_validation import CommonPasswordValidator
    return frozenset(CommonPasswordValidator().passwords)


def too_simple(new: str, user=None) -> bool:
    """Mot de passe évident : très courant, un seul caractère répété, une suite (123456, abcdef) ou l'identifiant, le téléphone, le nom de la personne."""
    p = new.strip().lower()
    if p in _common() or len(set(p)) < 3:
        return True
    if len({ord(b) - ord(a) for a, b in zip(p, p[1:])}) == 1:
        return True
    if user is None:
        return False
    digits = re.sub(r"\D", "", user.phone or "")
    own = {(user.username or "").lower(), (user.full_name or "").lower(), (user.full_name or "").lower().replace(" ", ""), (user.email or "").lower(), digits}
    return p in own - {""}


def check_new_password(new: str, confirm: str | None = None, current: str | None = None, user=None) -> None:
    n = min_length(user)
    if len(new) < n:
        raise serializers.ValidationError({"new": f"Le mot de passe doit contenir au moins {n} caractères."})
    if confirm is not None and new != confirm:
        raise serializers.ValidationError({"confirm": "Les deux mots de passe ne sont pas identiques."})
    if current is not None and new == current:
        raise serializers.ValidationError({"new": "Le nouveau mot de passe doit être différent de l’actuel."})
    if too_simple(new, user):
        raise serializers.ValidationError({"new": TROP_SIMPLE})
