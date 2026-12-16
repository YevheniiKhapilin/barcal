from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from math import ceil
from typing import Annotated

import httpx
from pydantic import BaseModel, Field, FiniteFloat, ValidationError

from . import __version__

OFF_BASE_URL = "https://world.openfoodfacts.org"
OFF_USER_AGENT = f"BarCal/{__version__} (https://github.com/YevheniiKhapilin/barcal)"
BARCODE_PATTERN = r"^(?:[0-9]{8}|[0-9]{12}|[0-9]{13})$"


class Nutrition(BaseModel):
    kcal: Annotated[FiniteFloat, Field(ge=0)]
    protein: Annotated[FiniteFloat, Field(ge=0)]
    fat: Annotated[FiniteFloat, Field(ge=0)]
    carbs: Annotated[FiniteFloat, Field(ge=0)]

    def for_portion(self, grams: float) -> "Nutrition":
        factor = grams / 100
        return Nutrition(**{key: value * factor for key, value in self.model_dump().items()})


class NutritionPer100g(Nutrition):
    kcal: Annotated[FiniteFloat, Field(ge=0, le=1000)]
    protein: Annotated[FiniteFloat, Field(ge=0, le=100)]
    fat: Annotated[FiniteFloat, Field(ge=0, le=100)]
    carbs: Annotated[FiniteFloat, Field(ge=0, le=100)]


class Product(BaseModel):
    barcode: Annotated[str, Field(pattern=BARCODE_PATTERN)]
    name: Annotated[str, Field(min_length=1, max_length=300)]
    per_100g: NutritionPer100g


class UnknownProduct(Exception):
    pass


class IncompleteNutrition(Exception):
    pass


class SourceUnavailable(Exception):
    def __init__(self, retry_after: int | None = None):
        self.retry_after = retry_after


def retry_delay(value: str) -> int:
    if value.isdecimal() and len(value) <= 6:
        return max(1, int(value))
    try:
        until = parsedate_to_datetime(value)
        return max(1, ceil((until - datetime.now(UTC)).total_seconds()))
    except (ValueError, TypeError, OverflowError):
        return 60


async def find_product(client: httpx.AsyncClient, barcode: str) -> Product:
    try:
        response = await client.get(
            f"/api/v2/product/{barcode}.json",
            params={"fields": "product_name,nutriments,nutrition_data_per,product_quantity_unit"},
        )
        if response.status_code == 404:
            raise UnknownProduct
        retry = response.headers.get("Retry-After", "")
        if response.status_code == 429 or (response.status_code == 503 and retry):
            raise SourceUnavailable(retry_after=retry_delay(retry))
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise SourceUnavailable from exc

    if not isinstance(payload, dict):
        raise SourceUnavailable
    if payload.get("status") == 0:
        raise UnknownProduct
    product = payload.get("product")
    if not isinstance(product, dict):
        raise SourceUnavailable

    # Legacy OFF fields can use the same suffix for volume-based labels.
    basis = str(product.get("nutrition_data_per", "")).lower()
    unit = str(product.get("product_quantity_unit", "")).lower()
    if basis == "100ml" or unit in {"ml", "cl", "dl", "l"}:
        raise IncompleteNutrition

    raw = product.get("nutriments")
    if not isinstance(raw, dict):
        raise IncompleteNutrition

    kcal = raw.get("energy-kcal_100g")
    if kcal is None and raw.get("energy-kj_100g") is not None:
        try:
            kcal = float(raw["energy-kj_100g"]) / 4.184
        except (ValueError, TypeError, OverflowError) as exc:
            raise IncompleteNutrition from exc

    name = product.get("product_name")
    name = name.strip()[:300] if isinstance(name, str) else ""
    try:
        return Product(
            barcode=barcode,
            name=name or f"Продукт {barcode}",
            per_100g=NutritionPer100g(
                kcal=kcal,
                protein=raw.get("proteins_100g"),
                fat=raw.get("fat_100g"),
                carbs=raw.get("carbohydrates_100g"),
            ),
        )
    except ValidationError as exc:
        raise IncompleteNutrition from exc
