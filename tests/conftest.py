"""Pytest fixtures providing isolated temporary SQLite databases & authenticated clients."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

# Disable background simulator loop inside tests for deterministic assertions
os.environ["ORDER_SIMULATOR_ENABLED"] = "false"

from app.auth import create_access_token, register_user
from app.db import init_db, set_db_path
from app.main import app
from app.schemas import DietaryPreference, SignupRequest, UserProfileOut
from app.seed import seed_catalog


@pytest.fixture()
def isolated_db(tmp_path: Path) -> Iterator[Path]:
    db_file = tmp_path / "test_twiggly.db"
    set_db_path(str(db_file))
    init_db()
    seed_catalog()
    yield db_file
    set_db_path(str(db_file))


@pytest.fixture()
def client(isolated_db: Path) -> Iterator[TestClient]:
    with TestClient(app) as tc:
        yield tc


@pytest.fixture()
def veg_peanut_user(isolated_db: Path) -> tuple[UserProfileOut, str]:
    user = register_user(
        SignupRequest(
            email="veg_peanut@test.ai",
            password="StrongPassword@1",
            full_name="Meera Veg",
            dietary_preference=DietaryPreference.VEGETARIAN,
            allergens=["peanuts"],
            default_budget=800.0,
        )
    )
    return user, create_access_token(user.id, user.email)


@pytest.fixture()
def jain_user(isolated_db: Path) -> tuple[UserProfileOut, str]:
    user = register_user(
        SignupRequest(
            email="jain@test.ai",
            password="StrongPassword@2",
            full_name="Rohan Jain",
            dietary_preference=DietaryPreference.JAIN,
            allergens=["dairy"],
            default_budget=700.0,
        )
    )
    return user, create_access_token(user.id, user.email)


@pytest.fixture()
def nonveg_user(isolated_db: Path) -> tuple[UserProfileOut, str]:
    user = register_user(
        SignupRequest(
            email="nonveg@test.ai",
            password="StrongPassword@3",
            full_name="Kabir NonVeg",
            dietary_preference=DietaryPreference.NON_VEGETARIAN,
            allergens=[],
            default_budget=3000.0,
        )
    )
    return user, create_access_token(user.id, user.email)
