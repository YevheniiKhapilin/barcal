from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, FiniteFloat

from . import goals
from .accounts import Account
from .diary import DailyLog, DiaryDay, EntryConflict
from .goals import Goal, GoalInput
from .products import Product

router = APIRouter(prefix="/api")


class PortionInput(BaseModel):
    grams: Annotated[FiniteFloat, Field(strict=True, ge=0.1, le=10000)]


class EntryInput(PortionInput):
    product: Product


async def current_diary(request: Request, user: Account) -> DiaryDay:
    state = request.app.state
    day = datetime.now(state.timezone).date()
    return DiaryDay(state.database, user.id, day)


Today = Annotated[DiaryDay, Depends(current_diary)]


def calculate_goal(data: GoalInput) -> Goal:
    try:
        return goals.calculate(data)
    except goals.GoalError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/goals/preview")
async def preview_goal(data: GoalInput, user: Account) -> Goal:
    return calculate_goal(data)


@router.put("/goals")
async def set_goal(data: GoalInput, diary: Today) -> DailyLog:
    return await diary.set_goal(calculate_goal(data))


@router.delete("/goals")
async def disable_goal(diary: Today) -> DailyLog:
    return await diary.set_goal(None)


@router.get("/today")
async def today(diary: Today) -> DailyLog:
    return await diary.read()


@router.post("/entries", status_code=201)
async def add_entry(entry: EntryInput, diary: Today) -> DailyLog:
    return await diary.add(entry.product, entry.grams)


async def change_entry(diary: DiaryDay, revision: str, grams: float | None) -> DailyLog:
    try:
        return await diary.change(revision, grams)
    except EntryConflict as exc:
        raise HTTPException(409, "Запись изменилась или уже недоступна. Обновите дневник.") from exc


@router.patch("/entries/{revision}")
async def edit_entry(revision: str, portion: PortionInput, diary: Today) -> DailyLog:
    return await change_entry(diary, revision, portion.grams)


@router.delete("/entries/{revision}")
async def delete_entry(revision: str, diary: Today) -> DailyLog:
    return await change_entry(diary, revision, None)
