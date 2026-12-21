"""The section models of ``nl2sql.config``, built in code.

One test per rule the config gives a section.
"""
from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from nl2sql.config import (
    LLM, AgentLLM, Config, Curated, Datasource, Embeddings, Limits, Policies, Role, SecretProviderConfig, Secrets,
    Settings, Storage
)


def minimal(**overrides) -> Config:
    sections = dict(
        datasources=[],
        llm=LLM(provider="anthropic", model="claude-sonnet-5-5"),
        embeddings=Embeddings(provider="local"),
        policies=Policies.allow_all(),
        storage=Storage(path=".nl2sql"),
    )
    sections.update(overrides)
    return Config(**sections)


# ---------------------------------------------------------------- Config

def test_with_datasource_returns_a_new_config():
    cfg = minimal()
    shop = Datasource(id="shop", type="sqlite", connection={"database": "shop.db"})
    added = cfg.with_datasource(shop)
    assert cfg.datasources == []
    assert added.datasources == [shop]


def test_with_datasource_rejects_an_id_already_present():
    cfg = minimal(datasources=[Datasource(id="shop", type="sqlite")])
    with pytest.raises(ValueError, match="shop"):
        cfg.with_datasource(Datasource(id="shop", type="postgres"))


def test_datasource_ids_are_unique():
    with pytest.raises(ValidationError, match="duplicate datasource id"):
        minimal(datasources=[Datasource(id="a", type="sqlite"), Datasource(id="a", type="sqlite")])


def test_curated_off_by_copying_without_it():
    cfg = minimal(curated=Curated())
    assert cfg.model_copy(update={"curated": None}).curated is None


# ---------------------------------------------------------------- Datasource

def test_datasource_needs_a_type_or_an_adapter():
    with pytest.raises(ValidationError, match="type"):
        Datasource(id="shop")
    adapter = object()
    assert Datasource(id="dw", adapter=adapter).adapter is adapter


def test_limits_are_one_place_each():
    ds = Datasource(id="shop", type="sqlite", limits={"row_limit": 1000, "timeout_ms": 8000, "max_bytes": 10})
    assert (ds.limits.row_limit, ds.limits.timeout_ms, ds.limits.max_bytes) == (1000, 8000, 10)
    with pytest.raises(ValidationError):
        Limits(row_limit=0)


def test_preferred_tables_rejects_a_blank_name():
    with pytest.raises(ValidationError, match="blank"):
        Datasource(id="shop", type="sqlite", preferred_tables=["public.orders", " "])


# ---------------------------------------------------------------- LLM

def test_llm_needs_a_provider_when_the_model_is_a_name():
    with pytest.raises(ValidationError, match="provider"):
        LLM(model="claude-sonnet-5-5")


def test_llm_model_may_be_an_object_without_a_provider():
    model = object()
    assert LLM(model=model).model is model


def test_llm_temperature_null_means_send_none():
    assert LLM(provider="openai", model="m", temperature=None).temperature is None


def test_agent_names_are_the_node_names():
    agents = {name: AgentLLM(model="x") for name in (
        "curated_matcher", "datasource_resolver", "decomposer", "ast_planner",
        "refiner", "answer_synthesizer", "profiler")}
    assert set(LLM(provider="openai", model="m", agents=agents).agents) == set(agents)
    with pytest.raises(ValidationError):
        LLM(provider="openai", model="m", agents={"astplanner": AgentLLM(model="x")})


# ---------------------------------------------------------------- Embeddings

def test_embeddings_needs_a_provider_or_an_instance():
    assert Embeddings(provider="local").model is None
    with pytest.raises(ValidationError, match="provider"):
        Embeddings()
    instance = object()
    assert Embeddings(instance=instance).instance is instance


# ---------------------------------------------------------------- Policies

def test_policies_allow_all_shorthand():
    policies = Policies.allow_all()
    assert policies.allow_all is True
    assert Policies().allow_all is False


@pytest.mark.parametrize("extra", [{"default_role": "viewer"}, {"roles": {"viewer": {"description": "v"}}}])
def test_allow_all_cannot_be_combined_with_roles(extra):
    with pytest.raises(ValidationError, match="allow_all"):
        Policies(allow_all=True, **extra)


def test_role_has_no_role_field():
    with pytest.raises(ValidationError):
        Role(description="d", role="analyst")
    role = Role(description="d", allow=["sales"], deny=["sales.audit.*"])
    assert (role.allow, role.deny) == (["sales"], ["sales.audit.*"])


@pytest.mark.parametrize("pattern", ["", "sales..orders", "a.b.c.d"])
def test_role_rejects_a_badly_formed_pattern(pattern):
    with pytest.raises(ValidationError, match="Invalid pattern"):
        Role(description="d", allow=[pattern])


# ---------------------------------------------------------------- Storage

# ---------------------------------------------------------------- Secrets

def test_env_is_a_reserved_secret_provider_id():
    with pytest.raises(ValidationError, match="reserved"):
        Secrets(providers=[SecretProviderConfig(id="env", type="aws")])


def test_secret_provider_ids_are_unique():
    with pytest.raises(ValidationError, match="duplicate"):
        Secrets(providers=[SecretProviderConfig(id="v", type="aws"), SecretProviderConfig(id="v", type="aws")])


def test_secret_provider_keeps_its_own_settings_for_the_provider_to_check():
    provider = SecretProviderConfig(id="vault", type="hashicorp", url="https://vault")
    assert provider.model_extra == {"url": "https://vault"}


# ---------------------------------------------------------------- Curated

def test_curated_body_is_keyed_by_datasource():
    curated = Curated(datasources={"shop": {"verified_queries": [{
        "id": "top_customers", "description": "d", "questions": ["Top customers?"],
        "sql": "SELECT 1"}]}})
    assert curated.datasources["shop"].verified_queries[0].id == "top_customers"


# ---------------------------------------------------------------- Settings

def test_settings_pins_the_date():
    assert Settings(pipeline={"today": "2013-12-31"}).pipeline.today == date(2013, 12, 31)


@pytest.mark.parametrize("update", [
    {"curated": {"match_floor": 1.5}},
    {"curated": {"match_top_k": 0}},
    {"results": {"fetch_batch_size": 0}},
    {"traces": {"mode": "sometimes"}},
    {"observability": {"exporter": "jaeger"}},
])
def test_settings_keep_todays_validation(update):
    with pytest.raises(ValidationError):
        Settings.model_validate(update)


# ---------------------------------------------------------------- Api

def test_default_role_must_be_one_of_the_roles():
    with pytest.raises(ValidationError, match="default_role"):
        Policies(default_role="viewer", roles={"admin": Role(description="a")})
    assert Policies(default_role="viewer", roles={"viewer": Role(description="v")}).default_role == "viewer"
