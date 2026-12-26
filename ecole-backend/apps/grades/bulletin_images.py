"""Images du bulletin choisies par l'école (réglage `SchoolSettings.bulletin_images`, pour chaque cursus) :
bannière d'en-tête (remplace l'en-tête habituel), filigrane (au centre de la page, très pâle), signature scannée et
tampon de la direction (dans le cadre des signatures). Chaque image est une data URL PNG, JPEG ou WebP.
Une image illisible n'empêche jamais un bulletin : elle est simplement omise."""
import base64
import io
import re

from reportlab.lib.utils import ImageReader

from apps.core.pdfutil import IMAGE_FORMATS

KEYS = ("banniere", "filigrane", "signature", "tampon")
LABELS = {"banniere": "la bannière", "filigrane": "le filigrane", "signature": "la signature", "tampon": "le tampon"}
MAX_CHARS = {"banniere": 700_000, "filigrane": 500_000, "signature": 250_000, "tampon": 350_000}   # ≈ 500, 370, 180 et 260 Ko
DATA_URL = re.compile(r"data:image/(png|jpeg|webp);base64,[A-Za-z0-9+/=]+")


def _pil(data_url: str):
    from PIL import Image
    img = Image.open(io.BytesIO(base64.b64decode(data_url.split(",", 1)[1])), formats=IMAGE_FORMATS)
    img.load()
    return img


def validate(patch, current: dict) -> dict:
    """Applique `{clé: data URL ou ""}` aux images actuelles ; "" retire l'image. Lève ValueError (message en français)."""
    if not isinstance(patch, dict) or not patch or set(patch) - set(KEYS):
        raise ValueError("Image du bulletin inconnue.")
    out = {k: v for k, v in (current or {}).items() if k in KEYS and v}
    for k, v in patch.items():
        v = str(v or "")
        if not v:
            out.pop(k, None)
            continue
        if not DATA_URL.fullmatch(v):
            raise ValueError(f"Pour {LABELS[k]}, choisissez une image PNG, JPEG ou WebP.")
        if len(v) > MAX_CHARS[k]:
            raise ValueError(f"L’image choisie pour {LABELS[k]} est trop lourde ({MAX_CHARS[k] * 3 // 4 // 1000} Ko au maximum). Réduisez-la puis réessayez.")
        try:
            w, h = _pil(v).size
        except Exception:  # noqa: BLE001
            raise ValueError(f"L’image choisie pour {LABELS[k]} est illisible.") from None
        if w < 20 or h < 20:
            raise ValueError(f"L’image choisie pour {LABELS[k]} est trop petite.")
        out[k] = v
    return out


def reader(data_url: str | None, opacity: float | None = None):
    """Image prête pour le PDF (None si absente ou illisible). `opacity` : image pâlie (filigrane)."""
    if not data_url:
        return None
    try:
        img = _pil(data_url)
        if opacity is not None:
            img = img.convert("RGBA")
            alpha = img.getchannel("A").point(lambda a: int(a * opacity))
            img.putalpha(alpha)
        return ImageReader(img)
    except Exception:  # noqa: BLE001
        return None


def flowable(data_url: str | None, max_w: float, max_h: float):
    """Image à placer dans le bulletin (bannière, signature, tampon), dans la boîte max_w × max_h ; None si absente ou illisible."""
    if not data_url:
        return None
    try:
        from reportlab.platypus import Image
        w, h = _pil(data_url).size
        k = min(max_w / w, max_h / h)
        return Image(io.BytesIO(base64.b64decode(data_url.split(",", 1)[1])), width=w * k, height=h * k)
    except Exception:  # noqa: BLE001
        return None


def fit(r, max_w: float, max_h: float) -> tuple[float, float]:
    """Dimensions de l'image dans la boîte max_w × max_h, sans la déformer."""
    w, h = r.getSize()
    k = min(max_w / w, max_h / h)
    return w * k, h * k
