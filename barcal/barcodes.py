from io import BytesIO

import zxingcpp
from PIL import Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener

MAX_UPLOAD_BYTES = 16 * 1024 * 1024
MAX_IMAGE_PIXELS = 52_000_000
IMAGE_FORMATS = ("JPEG", "PNG", "WEBP", "HEIF")
BARCODE_FORMATS = (
    zxingcpp.BarcodeFormat.EAN13,
    zxingcpp.BarcodeFormat.EAN8,
    zxingcpp.BarcodeFormat.UPCA,
    zxingcpp.BarcodeFormat.UPCE,
)

register_heif_opener(thumbnails=False)


class PhotoError(ValueError):
    pass


def decode_barcode(data: bytes | bytearray) -> str:
    try:
        with Image.open(BytesIO(data), formats=IMAGE_FORMATS) as source:
            if source.width * source.height > MAX_IMAGE_PIXELS:
                raise PhotoError("Фото слишком большое. Уменьшите разрешение до 52 Мп.")
            ImageOps.exif_transpose(source, in_place=True)
            source.thumbnail((3200, 3200))
            image = source.convert("L")
    except PhotoError:
        raise
    except Image.DecompressionBombError as exc:
        raise PhotoError("Фото слишком большое. Уменьшите разрешение до 52 Мп.") from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise PhotoError("Не удалось открыть фото. Используйте JPEG, PNG, WebP или HEIC.") from exc

    matches = zxingcpp.read_barcodes(image, formats=BARCODE_FORMATS)
    codes = {match.text for match in matches if match.valid}
    if not codes:
        raise PhotoError("Штрихкод EAN/UPC не читается. Снимите его целиком, ближе и без бликов.")
    if len(codes) > 1:
        raise PhotoError("На фото несколько штрихкодов. Сфотографируйте один продукт.")
    return codes.pop()
