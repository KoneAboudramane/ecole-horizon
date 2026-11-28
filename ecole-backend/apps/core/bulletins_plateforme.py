"""Demandes de bulletin personnalisé, côté administrateur de la plateforme (portail plateforme.html, onglet « Bulletins »).

L'administrateur ouvre le modèle envoyé par l'école, prépare la présentation (groupes de matières, colonnes, titres…),
la vérifie avec un PDF d'essai sur un élève de l'école, puis l'envoie : l'école la valide ou demande une correction.
Une demande peut être marquée « sur mesure » quand le modèle exige un bulletin programmé spécialement (étape suivante)."""
from django.db.models import Q
from django.http import HttpResponse
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.grades import bulletin_config, bulletin_images, demandes, modeles_sur_mesure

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
        _notify_direction(d.etablissement_id, "Votre bulletin personnalisé est prêt : vérifiez l’aperçu puis validez-le dans Paramètres.")


def _notify_direction(etab_id: int, text: str):
    from apps.accounts.models import User
    from apps.notifications.services import notify
    with tenant_context(etab_id):
        users = User.objects.filter(role__in=("directeur", "admin"), is_active=True)
        notify(users, text, kind="systeme", page="parametres")


class PlatformRequestFileView(APIView):
    permission_classes = [IsPlatformAdmin]

    def get(self, request, pk):
        return demandes.file_response(_get(pk))


def trial_pdf(request, etab_id: int, cursus_id: int | None, prop: dict, template: str = "", images: dict | None = None,
              modele_sur_mesure: str | None = None) -> HttpResponse:
    """Bulletin d'essai du premier élève de l'école (dans ce cursus) avec la présentation donnée ; rien n'est enregistré."""
    from apps.academics.models import SchoolClass, SchoolSettings
    from apps.grades import bulletin_pdf, calc
    from apps.grades.views import _verify_base, current_term
    with tenant_context(etab_id), cursus_context(cursus_id):
        cfg = SchoolSettings.load()
        cfg.bulletin = prop
        if images is not None:
            cfg.bulletin_images = images
        if modele_sur_mesure is not None:
            cfg.modele_sur_mesure = modele_sur_mesure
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
        tpl = template if template in dict(SchoolSettings.TEMPLATES) else cfg.template
        pdf = bulletin_pdf.build_bulletins_pdf([student], term, stats, cfg, only_published=False, tpl=tpl, verify_base=_verify_base(request))
    resp = HttpResponse(pdf, content_type="application/pdf")
    resp["Content-Disposition"] = 'inline; filename="bulletin-essai.pdf"'
    resp["Cache-Control"] = "private, no-store"
    return resp


class PlatformTrialPdfView(APIView):
    """POST `{proposition, template}` : bulletin d'essai d'un élève de l'école avec la présentation préparée (rien n'est enregistré)."""

    permission_classes = [IsPlatformAdmin]

    @extend_schema(request={"application/json": {"type": "object"}}, responses={200: {"type": "object"}})
    def post(self, request, pk):
        d = _get(pk)
        prop = demandes.check_proposition(d, request.data.get("proposition"))
        return trial_pdf(request, d.etablissement_id, d.cursus_id, prop, str(request.data.get("template") or ""))


# ---------- Bulletin d'une école, modifié directement par la plateforme (l'école a appelé, sans passer par une demande) ----------
def _school_cursus(pk, cid):
    from apps.academics.models import Cursus

    from .models import Etablissement
    etab = Etablissement.objects.filter(pk=pk).first()
    c = Cursus.all_objects.filter(pk=cid, etablissement=etab).first() if etab else None
    if c is None:
        raise NotFound()
    return etab, c


def _requests(etab, c):
    """Modèles envoyés pour ce cursus (et ceux d'une école à un seul cursus, enregistrés sans cursus), les plus récents d'abord."""
    return DemandeBulletin.objects.select_related("cursus", "etablissement", "par").filter(etablissement=etab).filter(
        Q(cursus=c) | Q(cursus__isnull=True)).order_by("-cree")


class SchoolBulletinModelView(APIView):
    """POST (multipart) `fichier`, `remarque` : la plateforme dépose le modèle de bulletin reçu de l'école (par téléphone,
    e-mail, WhatsApp…) pour ce cursus. Il est rangé avec les demandes (« en cours ») et se clôt quand la présentation est appliquée."""

    permission_classes = [IsPlatformAdmin]
    parser_classes = [MultiPartParser, FormParser]

    @extend_schema(request={"multipart/form-data": {"type": "object"}}, responses={201: {"type": "object"}})
    def post(self, request, pk, cid):
        etab, c = _school_cursus(pk, cid)
        data, kind, nom = demandes.read_upload(request)
        if _requests(etab, c).filter(statut__in=DemandeBulletin.OUVERTES).exists():
            raise ValidationError({"detail": "Une demande est déjà ouverte pour ce cursus : ouvrez-la dans l’onglet « Bulletins » pour y travailler."})
        remarque = str(request.data.get("remarque") or "").strip()[:1000]
        DemandeBulletin.objects.create(etablissement=etab, cursus=c, statut="en_cours", remarque=remarque, fichier=data, fichier_nom=nom,
                                       fichier_type=kind, par=request.user)
        plog(request, "Modèle de bulletin déposé", f"{etab.nom} · {c.nom}", etab=etab)
        return Response(SchoolBulletinView()._state(etab, c), status=201)


def _check(etab, c, prop) -> dict:
    try:
        out = bulletin_config.validate(prop or {}, {s["code"] for s in demandes.subject_codes(etab.pk, c.pk)})
    except ValueError as e:
        raise ValidationError({"presentation": [str(e)]}) from None
    return {} if out == bulletin_config.normalize({}) else out   # rien de changé : bulletin habituel


class SchoolBulletinView(APIView):
    """Bulletin d'une école pour un cursus, depuis la fiche de l'école dans le portail.

    GET : matières, présentation, modèle habituel, images, modèle sur mesure et demande ouverte éventuelle.
    PATCH : `presentation`, `template`, `images` (`{clé: data URL ou ""}`), `modele_sur_mesure` (code ou "") ; appliqués tout de
    suite aux bulletins de l'école. `prevenir: true` envoie une notification à la direction de l'école."""

    permission_classes = [IsPlatformAdmin]

    def _state(self, etab, c) -> dict:
        from apps.academics.models import SchoolSettings
        with tenant_context(etab.pk), cursus_context(c.pk):
            cfg = SchoolSettings.load()
            state = {"presentation": cfg.bulletin or {}, "template": cfg.template, "images": cfg.bulletin_images or {},
                     "modele_sur_mesure": cfg.modele_sur_mesure}
        toutes = list(_requests(etab, c))
        ouverte = next((d for d in toutes if d.statut in DemandeBulletin.OUVERTES), None)
        return dict(state, cursus=c.pk, cursus_nom=c.nom, matieres=demandes.subject_codes(etab.pk, c.pk),
                    modeles_sur_mesure=modeles_sur_mesure.choix(),
                    demande=demandes.row(ouverte, platform=True) if ouverte else None,
                    modeles=[{k: v for k, v in demandes.row(d).items() if k not in ("proposition",)} for d in toutes[:20]])

    def get(self, request, pk, cid):
        return Response(self._state(*_school_cursus(pk, cid)))

    @extend_schema(request={"application/json": {"type": "object"}}, responses={200: {"type": "object"}})
    def patch(self, request, pk, cid):
        from apps.academics.models import SchoolSettings
        etab, c = _school_cursus(pk, cid)
        data, changes = request.data, []
        with tenant_context(etab.pk), cursus_context(c.pk):
            cfg = SchoolSettings.load()
            fields = []
            if "presentation" in data:
                cfg.bulletin = _check(etab, c, data["presentation"])
                fields.append("bulletin")
                changes.append("présentation")
            if "template" in data:
                if data["template"] not in dict(SchoolSettings.TEMPLATES):
                    raise ValidationError({"template": ["Modèle inconnu."]})
                cfg.template = data["template"]
                fields.append("template")
                changes.append("modèle " + cfg.get_template_display())
            if "images" in data:
                try:
                    cfg.bulletin_images = bulletin_images.validate(data["images"], cfg.bulletin_images or {})
                except ValueError as e:
                    raise ValidationError({"images": [str(e)]}) from None
                fields.append("bulletin_images")
                changes.append("images")
            if "modele_sur_mesure" in data:
                code = str(data.get("modele_sur_mesure") or "")
                if code and modeles_sur_mesure.get(code) is None:
                    raise ValidationError({"modele_sur_mesure": ["Modèle sur mesure inconnu."]})
                cfg.modele_sur_mesure = code
                fields.append("modele_sur_mesure")
                changes.append("modèle sur mesure : " + (modeles_sur_mesure.get(code).nom if code else "aucun"))
            if fields:
                cfg.save(update_fields=fields)
        if "bulletin" in fields:
            # Le modèle déposé par la plateforme (l'école a appelé) est traité : la présentation appliquée le clôt
            for d in _requests(etab, c).filter(statut__in=("envoyee", "en_cours"), par__is_superuser=True, par__etablissement__isnull=True):
                d.proposition, d.statut = cfg.bulletin, "validee"
                d.save(update_fields=["proposition", "statut", "maj"])
        if changes:
            plog(request, "Bulletin de l’école modifié", f"{etab.nom} · {c.nom} : {', '.join(changes)}", etab=etab)
        if changes and data.get("prevenir"):
            _notify_direction(etab.pk, "La plateforme a mis à jour la présentation de vos bulletins : vérifiez l’aperçu dans Paramètres.")
        return Response(self._state(etab, c))


class SchoolBulletinTrialView(APIView):
    """POST `{presentation, template, modele_sur_mesure}` : PDF d'essai avec ces réglages (rien n'est enregistré)."""

    permission_classes = [IsPlatformAdmin]

    @extend_schema(request={"application/json": {"type": "object"}}, responses={200: {"type": "object"}})
    def post(self, request, pk, cid):
        etab, c = _school_cursus(pk, cid)
        code = request.data.get("modele_sur_mesure")
        if code is not None and code and modeles_sur_mesure.get(str(code)) is None:
            raise ValidationError({"modele_sur_mesure": ["Modèle sur mesure inconnu."]})
        return trial_pdf(request, etab.pk, c.pk, _check(etab, c, request.data.get("presentation")), str(request.data.get("template") or ""),
                         modele_sur_mesure=None if code is None else str(code))
