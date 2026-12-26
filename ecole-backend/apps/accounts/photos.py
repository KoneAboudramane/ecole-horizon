"""Photos de profil : l'image envoyée est toujours réenregistrée par le serveur."""
from io import BytesIO

from django.core.files.base import ContentFile

from apps.core.pdfutil import IMAGE_FORMATS

COTE = 800


def clean_photo(f) -> ContentFile | None:
    """Photo remise dans le bon sens, réduite et réenregistrée en JPEG : ni métadonnées (lieu GPS, appareil), ni contenu caché, ni extension choisie
    par l'expéditeur. None si le fichier n'est pas une image lisible."""
    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        im = Image.open(f, formats=IMAGE_FORMATS)
        im.load()
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info:   # fond blanc sous les parties transparentes
            im = im.convert("RGBA")
            fond = Image.new("RGBA", im.size, "white")
            fond.alpha_composite(im)
            im = fond
        im = im.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None
    im.thumbnail((COTE, COTE))
    buf = BytesIO()
    im.save(buf, "JPEG", quality=85, optimize=True)
    return ContentFile(buf.getvalue(), name="photo.jpg")
