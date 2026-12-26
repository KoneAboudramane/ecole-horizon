from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework.exceptions import ValidationError
from rest_framework.views import exception_handler as drf_handler


def _bad_filter(exc, context) -> bool:
    """Filtre illisible dans l'adresse d'une lecture (`?class=abc`, `?from=hier`) : une erreur de la demande, pas une panne du serveur.
    Limité aux messages de conversion de Django et de Python, pour ne pas masquer un vrai défaut du code."""
    req = context.get("request")
    if req is None or req.method not in ("GET", "HEAD") or not req.query_params:
        return False
    if isinstance(exc, DjangoValidationError):
        return True
    msg = str(exc)
    return isinstance(exc, (ValueError, OverflowError)) and ("expected a number but got" in msg or "isoformat" in msg or "invalid literal for int()" in msg or "too large" in msg)


def exception_handler(exc, context):
    """Réponses d'erreur homogènes : toujours un champ `detail` lisible, `errors` pour le détail par champ."""
    if _bad_filter(exc, context):
        exc = ValidationError({"detail": "Un des filtres de la demande n’est pas valable (nombre ou date attendus)."})
    resp = drf_handler(exc, context)
    if resp is None:
        return resp
    data = resp.data
    if isinstance(data, dict) and "detail" in data and len(data) == 1:
        resp.data = {"detail": str(data["detail"])}
    elif isinstance(data, dict):
        first = next((v for v in data.values()), "Requête invalide.")
        while isinstance(first, (list, tuple)) and first:
            first = first[0]
        resp.data = {"detail": str(first) if not isinstance(first, dict) else "Requête invalide.", "errors": data}
    elif isinstance(data, list):
        resp.data = {"detail": str(data[0]) if data else "Requête invalide."}
    return resp


def field_error(errors: dict, status: int = 400):
    """Réponse d'erreur au même format que celles du gestionnaire d'exceptions : `detail` lisible + `errors` par champ."""
    from rest_framework.response import Response
    first = next(iter(errors.values()))
    while isinstance(first, (list, tuple)) and first:
        first = first[0]
    return Response({"detail": str(first), "errors": errors}, status=status)
