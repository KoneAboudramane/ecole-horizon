"""Le fondateur gère désormais les comptes (lui seul gère ceux de la direction) : les écoles existantes reçoivent ce droit.
Dans une école sans compte de fondateur, le directeur qui gère déjà les rôles le reçoit à sa place ; si personne n'y gère les rôles, il reçoit
les deux, comme à la création d'une école sans fondateur : sans cela, plus personne ne pourrait gérer le compte du comptable."""
from django.db import migrations


def donner(apps, schema_editor):
    Role, User = apps.get_model("accounts", "Role"), apps.get_model("accounts", "User")
    fondateurs, directeurs = (set(User._base_manager.filter(role=r, is_active=True).values_list("etablissement_id", flat=True)) for r in ("fondateur", "directeur"))
    roles = list(Role._base_manager.all())
    geres = {r.etablissement_id for r in roles if r.base != "fondateur" and "roles.manage" in r.perms}
    for r in roles:
        ajout = set()
        if r.base == "fondateur":
            ajout = {"accounts"}
        elif r.base == "directeur" and r.etablissement_id not in fondateurs:
            if "roles.manage" in r.perms:
                ajout = {"accounts"}
            elif r.key == "directeur" and r.etablissement_id in directeurs - geres:
                ajout = {"accounts", "roles.manage"}
        if ajout - set(r.perms):
            r.perms = sorted({*r.perms, *ajout})
            r.save(update_fields=["perms"])


class Migration(migrations.Migration):

    dependencies = [("accounts", "0008_perimetre_cursus")]

    operations = [migrations.RunPython(donner, migrations.RunPython.noop)]
