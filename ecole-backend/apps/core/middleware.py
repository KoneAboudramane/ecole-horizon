from django.conf import settings

from .tenancy import UNSET, reset_current, reset_cursus, set_current, set_cursus


class ContentSecurityMiddleware:
    """Politique de sécurité du contenu des pages produites par Django (administration, pages d'erreur). Le site compilé reçoit la sienne de WhiteNoise.
    Hors développement seulement : la documentation interactive de l'API, absente en production, charge ses scripts ailleurs."""

    POLICY = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; object-src 'none'; base-uri 'self'; "
              "form-action 'self'; frame-ancestors 'none'")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if not settings.DEBUG and response.get("Content-Type", "").startswith("text/html"):
            response.headers.setdefault("Content-Security-Policy", self.POLICY)
        return response


class TenantMiddleware:
    """Garantit que le contexte d'établissement posé pendant une requête ne déborde jamais sur la suivante."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token, ctoken = set_current(UNSET), set_cursus(UNSET)
        try:
            return self.get_response(request)
        finally:
            reset_cursus(ctoken)
            reset_current(token)
