"""Sessions ouvertes d'un compte."""
from django.utils import timezone


def cut_sessions(user) -> None:
    """Coupe toutes les sessions ouvertes du compte (mot de passe changé ou réinitialisé, compte désactivé).

    Les jetons de renouvellement sont refusés tout de suite ; les jetons d'accès le sont aussi dès que le mot de passe change
    (réglage CHECK_REVOKE_TOKEN) ou que le compte est désactivé."""
    from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
    alive = OutstandingToken.objects.filter(user=user, expires_at__gt=timezone.now(), blacklistedtoken__isnull=True)
    BlacklistedToken.objects.bulk_create([BlacklistedToken(token=t) for t in alive], ignore_conflicts=True)
