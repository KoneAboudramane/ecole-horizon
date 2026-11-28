"""Demandes de bulletin personnalisé, côté administrateur de la plateforme (portail plateforme.html, onglet « Bulletins »).

L'administrateur ouvre le modèle envoyé par l'école, prépare la présentation (groupes de matières, colonnes, titres…),
la vérifie avec un PDF d'essai sur un élève de l'école, puis l'envoie : l'école la valide ou demande une correction.
Une demande peut être marquée « sur mesure » quand le modèle exige un bulletin programmé spécialement (étape suivante)."""
from django.http import HttpResponse
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.grades import demandes, modeles_sur_mesure

from .log import plog
from .models import DemandeBulletin
from .platform import IsPlatformAdmin
from .tenancy import cursus_context, tenant_context


def _get(pk) -> DemandeBulletin:
    d = DemandeBulletin.objects.select_related("etablissement", "cursus", "par").filter(pk=pk).first()
    if d is None:
        raise NotFound()
    return d


class PlatformRequestsView(APIView):
    """Toutes les demandes (les plus récentes d'abord) et le nombre de demandes à traiter."""

    permission_classes = [IsPlatformAdmin]

    def get(self, request):
        qs = DemandeBulletin.objects.select_related("etablissement", "cursus", "par")
        return Response({"a_traiter": qs.filter(statut__in=("envoyee", "en_cours", "a_corriger")).count(),
                         "demandes": [demandes.row(d, platform=True) for d in qs[:200]]})


class PlatformRequestView(APIView):
    """GET : la demande, les matières du cursus et la présentation actuelle de l'école.
    PATCH : `statut` (« en_cours »), `proposition`, `message`, `sur_mesure` ; `envoyer: true` transmet la proposition à l'école ;
    `modele_sur_mesure` (code d'un modèle programmé, ou "") l'attribue tout de suite à l'école pour ce cursus."""

    permission_classes = [IsPlatformAdmin]

    def get(self, request, pk):
        from apps.academics.models import SchoolSettings
        d = _get(pk)
        with tenant_context(d.etablissement_id), cursus_context(d.cursus_id):
            cfg = SchoolSettings.load()
            actuel, modele, sur_mesure = cfg.bulletin or {}, cfg.template, cfg.modele_sur_mesure
        return Response(dict(demandes.row(d, platform=True), matieres=demandes.subject_codes(d.etablissement_id, d.cursus_id),
                             presentation_actuelle=actuel, modele=modele, modele_sur_mesure=sur_mesure, modeles_sur_mesure=modeles_sur_mesure.choix()))

    @extend_schema(request={"application/json": {"type": "object"}}, responses={200: {"type": "object"}})
    def patch(self, request, pk):
        d = _get(pk)
        if d.statut in ("validee", "annulee"):
            raise ValidationError({"detail": "Cette demande est close."})
        fields = []
        if "proposition" in request.data:
            d.proposition = demandes.check_proposition(d, request.data["proposition"])
            fields.append("proposition")
        if "message" in request.data:
            d.message = str(request.data.get("message") or "").strip()[:1000]
            fields.append("message")
        if "sur_mesure" in request.data:
            d.sur_mesure = bool(request.data["sur_mesure"])
            fields.append("sur_mesure")
        if request.data.get("statut") == "en_cours" and d.statut in ("envoyee", "a_corriger"):
            d.statut = "en_cours"
            fields.append("statut")
        if "modele_sur_mesure" in request.data:
            self._assign(request, d, str(request.data.get("modele_sur_mesure") or ""))
        if request.data.get("envoyer"):
            demandes.check_proposition(d, d.proposition)
            d.statut = "prete"
            fields.append("statut")
        d.save(update_fields=[*set(fields), "maj"])
        if request.data.get("envoyer"):
            self._notify(d)
            plog(request, "Bulletin personnalisé proposé", d.etablissement.nom, etab=d.etablissement)
        elif fields:
            plog(request, "Demande de bulletin mise à jour", d.etablissement.nom, etab=d.etablissement)
        return Response(dict(demandes.row(d, platform=True), matieres=demandes.subject_codes(d.etablissement_id, d.cursus_id)))

    @staticmethod
    def _assign(request, d: DemandeBulletin, code: str):
        """Attribue (ou retire, code vide) un modèle programmé sur mesure à l'école, pour le cursus de la demande."""
        from apps.academics.models import SchoolSettings
        if code and modeles_sur_mesure.get(code) is None:
            raise ValidationError({"modele_sur_mesure": ["Modèle sur mesure inconnu."]})
        with tenant_context(d.etablissement_id), cursus_context(d.cursus_id):
            cfg = SchoolSettings.load()
            cfg.modele_sur_mesure = code
            cfg.save(update_fields=["modele_sur_mesure"])
        nom = modeles_sur_mesure.get(code).nom if code else "aucun (modèles habituels)"
        plog(request, "Modèle de bulletin sur mesure", f"{d.etablissement.nom} : {nom}", etab=d.etablissement)

    @staticmethod
    def _notify(d: DemandeBulletin):
        """La direction de l'école est prévenue qu'une proposition l'attend (Paramètres → Présentation du bulletin)."""
        from apps.accounts.models import User
        from apps.notifications.services import notify
        with tenant_context(d.etablissement_id):
            users = User.objects.filter(role__in=("directeur", "admin"), is_active=True)
            notify(users, "Votre bulletin personnalisé est prêt : vérifiez l’aperçu puis validez-le dans Paramètres.", kind="systeme", page="parametres")


class PlatformRequestFileView(APIView):
    permission_classes = [IsPlatformAdmin]

    def get(self, request, pk):
        return demandes.file_response(_get(pk))


class PlatformTrialPdfView(APIView):
    """POST `{proposition, template}` : bulletin d'essai d'un élève de l'école avec la présentation préparée (rien n'est enregistré)."""

    permission_classes = [IsPlatformAdmin]

    @extend_schema(request={"application/json": {"type": "object"}}, responses={200: {"type": "object"}})
    def post(self, request, pk):
        from apps.academics.models import SchoolClass, SchoolSettings
        from apps.grades import bulletin_pdf, calc
        from apps.grades.views import _verify_base, current_term
        d = _get(pk)
        prop = demandes.check_proposition(d, request.data.get("proposition"))
        with tenant_context(d.etablissement_id), cursus_context(d.cursus_id):
            cfg = SchoolSettings.load()
            cfg.bulletin = prop
            term = current_term(None)
            student, cl = None, None
            for c in SchoolClass.objects.order_by("id"):
                roster = calc.roster(c, term.year)
                if roster:
                    student, cl = roster[0], c
                    break
            if student is None:
                raise ValidationError({"detail": "Cette école n’a encore aucun élève dans une classe : l’essai est impossible."})
            student.school_class = cl
            stats = calc.compute_class(cl, term, only_published=False, compo_weight=float(cfg.compo_weight))
            pdf = bulletin_pdf.build_bulletins_pdf([student], term, stats, cfg, only_published=False, tpl=str(request.data.get("template") or cfg.template),
                                                   verify_base=_verify_base(request))
        resp = HttpResponse(pdf, content_type="application/pdf")
        resp["Content-Disposition"] = 'inline; filename="bulletin-essai.pdf"'
        resp["Cache-Control"] = "private, no-store"
        return resp
