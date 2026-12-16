from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

# Health Canada, adult EER coefficients: intercept, age, height, weight.
EQUATIONS = {
    "male": {
        "inactive": (753.07, -10.83, 6.50, 14.10),
        "low": (581.47, -10.83, 8.30, 14.94),
        "active": (1004.82, -10.83, 6.52, 15.91),
        "very_active": (-517.88, -10.83, 15.61, 19.11),
    },
    "female": {
        "inactive": (584.90, -7.01, 5.72, 11.71),
        "low": (575.77, -7.01, 6.60, 12.14),
        "active": (710.25, -7.01, 6.54, 12.34),
        "very_active": (511.83, -7.01, 9.07, 12.56),
    },
}
Objective = Literal["lose", "maintain", "gain"]
Grams = Annotated[float, Field(gt=0, le=3000, multiple_of=0.1)]


class Targets(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    kcal: int = Field(gt=0, le=12000)
    protein: Grams
    fat: Grams
    carbs: Grams


class ManualGoal(Targets):
    mode: Literal["manual"]


class AutoGoal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    mode: Literal["auto"]
    sex: Literal["male", "female"]
    age: int = Field(ge=19, le=100)
    height_cm: float = Field(ge=120, le=230)
    weight_kg: float = Field(ge=30, le=300)
    activity: Literal["inactive", "low", "active", "very_active"]
    objective: Objective


GoalInput = Annotated[ManualGoal | AutoGoal, Field(discriminator="mode")]


class Goal(Targets):
    mode: Literal["manual", "auto"]
    objective: Objective | None = None


class GoalError(ValueError):
    pass


def calculate(data: ManualGoal | AutoGoal) -> Goal:
    if isinstance(data, ManualGoal):
        return Goal(**data.model_dump())

    if data.objective == "lose" and data.weight_kg / (data.height_cm / 100) ** 2 < 18.5:
        raise GoalError("При ИМТ ниже 18,5 снижение веса не рассчитывается.")
    base, age, height, weight = EQUATIONS[data.sex][data.activity]
    maintenance = base + age * data.age + height * data.height_cm + weight * data.weight_kg
    adjustment = min(300, maintenance * 0.1)
    kcal = round(maintenance + adjustment * {"lose": -1, "maintain": 0, "gain": 1}[data.objective])
    if not 1200 <= kcal <= 6500:
        raise GoalError("Оценка вне диапазона калькулятора. Уточните цель со специалистом.")

    return Goal(
        mode="auto", objective=data.objective, kcal=kcal,
        protein=round(kcal * 0.20 / 4, 1),
        fat=round(kcal * 0.30 / 9, 1),
        carbs=round(kcal * 0.50 / 4, 1),
    )
