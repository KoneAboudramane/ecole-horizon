"""Demandes de bulletin personnalisé, côté école (Paramètres → Présentation du bulletin).

L'école envoie le modèle de bulletin qu'elle utilise (photo ou PDF) ; l'administrateur de la plateforme prépare la
présentation correspondante (apps.core.bulletins_plateforme) ; l'école la voit en aperçu, puis la valide (elle devient
la présentation du bulletin de ce cursus) ou demande une correction. Une seule demande ouverte par cursus."""
from django.http import HttpResponse
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.log import record
from apps.core.models import DemandeBulletin
from apps.core.permissions import has_perm
from apps.core.tenancy import UNSET, current, current_cursus, cursus_context, tenant_context

from . import bulletin_config

MAX_FICHIER = 5 * 1024 * 1024
SIGNATURES = {"application/pdf": (b"%PDF",), "image/png": (b"\x89PNG",), "image/jpeg": (b"\xff\xd8\xff",), "image/webp": (b"RIFF",)}


def row(d: DemandeBulletin, *, platform: bool = False) -> dict:
    out = {"id": d.pk, "statut": d.statut, "statut_label": d.get_statut_display(), "remarque": d.remarque, "fichier_nom": d.fichier_nom,
           "fichier_type": d.fichier_type, "proposition": d.proposition, "message": d.message, "correction": d.correction, "sur_mesure": d.sur_mesure,
           "cursus": d.cursus_id, "cursus_nom": d.cursus.nom if d.cursus_id else "", "cree": d.cree, "maj": d.maj,
           "par": d.par.name if d.par_id else "", "par_plateforme": bool(d.par_id and d.par.is_platform_admin)}
    if platform:
        out.update(ecole=d.etablissement.nom, ecole_code=d.etablissement.code, etablissement=d.etablissement_id)
    return out


def subject_codes(etab_id: int, cursus_id: int | None) -> list[dict]:
    """Matières du cursus de l'école (code et nom), pour préparer ou contrôler une présentation."""
    from apps.academics.models import Subject
    with tenant_context(etab_id), cursus_context(cursus_id):
        return list(Subject.objects.order_by("name").values("code", "name"))


def check_proposition(d: DemandeBulletin, proposition) -> dict:
    """Présentation contrôlée pour les matières du cursus de la demande (ValidationError sinon)."""
    try:
        return bulletin_config.validate(proposition or {}, {s["code"] for s in subject_codes(d.etablissement_id, d.cursus_id)})
    except ValueError as e:
        raise ValidationError({"proposition": [str(e)]}) from None


def read_upload(request) -> tuple[bytes, str, str]:
    """Le modèle de bulletin envoyé (champ `fichier`) : contenu, type reconnu à sa signature et nom nettoyé (ValidationError sinon)."""
    f = request.FILES.get("fichier")
    if f is None:
        raise ValidationError({"fichier": ["Choisissez la photo ou le PDF du bulletin utilisé par l’école."]})
    if f.size > MAX_FICHIER:
        raise ValidationError({"fichier": ["Fichier trop lourd (5 Mo au maximum). Réduisez la photo ou le PDF puis réessayez."]})
    data = f.read()
    kind = next((t for t, sig in SIGNATURES.items() if data.startswith(sig)), None)
    if kind is None or (kind == "image/webp" and data[8:12] != b"WEBP"):
        raise ValidationError({"fichier": ["Envoyez une photo (JPEG, PNG, WebP) ou un PDF."]})
    nom = "".join(c if c.isalnum() or c in "-_." else "-" for c in (f.name or "modele"))[-100:] or "modele"
    return data, kind, nom


def file_response(d: DemandeBulletin) -> HttpResponse:
    resp = HttpResponse(bytes(d.fichier), content_type=d.fichier_type)
    resp["Content-Disposition"] = f'inline; filename="{d.fichier_nom}"'
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


def _need_settings(request):
    if not has_perm(request.user, "settings"):
        raise PermissionDenied()


def _mine(request, pk) -> DemandeBulletin:
    _need_settings(request)
    d = DemandeBulletin.objects.select_related("cursus", "etablissement", "par").filter(pk=pk, etablissement_id=current()).first()
    if d is None:
        raise NotFound()
    return d


class SchoolRequestsView(APIView):
    """GET : demandes de l'école. POST (multipart) `fichier`, `remarque` : nouvelle demande pour le cursus en cours."""

    parser_classes = [MultiPartParser, FormParser, JSONParser]

    def get(self, request):
        _need_settings(request)
        qs = DemandeBulletin.objects.select_related("cursus", "etablissement", "par").filter(etablissement_id=current())
        return Response([row(d) for d in qs[:50]])

    @extend_schema(request={"multipart/form-data": {"type": "object"}}, responses={201: {"type": "object"}})
    def post(self, request):
        _need_settings(request)
        data, kind, nom = read_upload(request)
        cur = current_cursus()
        cursus_id = None if cur is UNSET else cur
        if DemandeBulletin.objects.filter(etablissement_id=current(), cursus_id=cursus_id, statut__in=DemandeBulletin.OUVERTES).exists():
            raise ValidationError({"detail": "Une demande est déjà en cours pour ce cursus : attendez la proposition ou annulez-la."})
        remarque = str(request.data.get("remarque") or "").strip()[:1000]
        d = DemandeBulletin.objects.create(etablissement_id=current(), cursus_id=cursus_id, remarque=remarque, fichier=data,
                                           fichier_nom=nom, fichier_type=kind, par=request.user)
        record("Bulletin personnalisé", "Modèle de bulletin envoyé à la plateforme", request=request)
        return Response(row(d), status=status.HTTP_201_CREATED)


class SchoolRequestFileView(APIView):
    """Le modèle envoyé par l'école (photo ou PDF)."""

    def get(self, request, pk):
        return file_response(_mine(request, pk))


class SchoolRequestActionView(APIView):
    """POST : `annuler` (avant la proposition), `valider` (applique la présentation proposée), `corriger` `{correction}`."""

    action = ""

    def post(self, request, pk):
        from apps.academics.models import SchoolSettings
        d = _mine(request, pk)
        if self.action == "annuler":
            if d.statut not in ("envoyee", "en_cours", "a_corriger"):
                raise ValidationError({"detail": "Cette demande ne peut plus être annulée."})
            d.statut = "annulee"
            d.save(update_fields=["statut", "maj"])
            record("Bulletin personnalisé", "Demande annulée", request=request)
        elif self.action == "valider":
            if d.statut != "prete":
                raise ValidationError({"detail": "Aucune proposition à valider pour cette demande."})
            prop = check_proposition(d, d.proposition)
            with cursus_context(d.cursus_id):
                cfg = SchoolSettings.load()
                cfg.bulletin = prop
                cfg.save(update_fields=["bulletin"])
            d.statut = "validee"
            d.save(update_fields=["statut", "maj"])
            record("Bulletin personnalisé", "Présentation proposée par la plateforme validée : elle s’applique aux bulletins", request=request)
        elif self.action == "corriger":
            if d.statut != "prete":
                raise ValidationError({"detail": "Aucune proposition à corriger pour cette demande."})
            txt = str(request.data.get("correction") or "").strip()[:1000]
            if not txt:
                raise ValidationError({"correction": ["Expliquez ce qu’il faut changer."]})
            d.statut, d.correction = "a_corriger", txt
            d.save(update_fields=["statut", "correction", "maj"])
            record("Bulletin personnalisé", "Correction demandée à la plateforme", request=request)
        return Response(row(d))
