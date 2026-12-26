"""Images reçues par le serveur : seuls JPEG, PNG et WebP sont ouverts, quel que soit le nom ou le type annoncé."""
import base64
import io
import re
from pathlib import Path

import pytest
from PIL import Image
from rest_framework.exceptions import ValidationError

from apps.accounts.photos import clean_photo
from apps.core.accueil import shrink
from apps.core.pdfutil import logo_reader
from apps.grades import bulletin_images


def image(fmt):
    b = io.BytesIO()
    Image.new("RGB", (900, 600), "green").save(b, fmt)
    b.seek(0)
    return b


def url(fmt):
    return "data:image/png;base64," + base64.b64encode(image(fmt).read()).decode()


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_usual_formats_are_accepted(fmt):
    assert clean_photo(image(fmt)) and shrink(image(fmt)) and logo_reader(url(fmt)).getSize() == (900, 600)
    assert bulletin_images.reader(url(fmt), 0.2) and bulletin_images.validate({"filigrane": url(fmt)}, {})


@pytest.mark.parametrize("fmt", ["TIFF", "GIF", "BMP"])
def test_other_formats_are_refused_even_renamed(fmt):
    assert clean_photo(image(fmt)) is None and logo_reader(url(fmt)) is None and bulletin_images.reader(url(fmt)) is None
    with pytest.raises(ValidationError):
        shrink(image(fmt))
    with pytest.raises(ValueError):
        bulletin_images.validate({"filigrane": url(fmt)}, {})


def test_no_image_is_opened_without_its_formats_nor_with_imagemath():
    """CVE-2026-137940 (ImageMath, sans correctif) ne concerne pas le projet tant que cette fonction n'y est pas utilisée."""
    for f in Path(__file__).resolve().parents[1].rglob("*.py"):
        if "test" in f.name:
            continue
        code = f.read_text(encoding="utf-8")
        assert "ImageMath" not in code, f
        for m in re.finditer(r"Image\.open\(.*", code):
            assert "formats=IMAGE_FORMATS" in m.group(), f
