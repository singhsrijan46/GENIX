"""Configuration management for GENIX."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _find_project_root() -> Path:
    """Locate the GENIX project root containing configs/."""
    env_root = os.environ.get("GENIX_ROOT_DIR")
    if env_root:
        return Path(env_root).resolve()
    current = Path(__file__).resolve()
    for parent in [current.parent, *current.parents]:
        if (parent / "configs" / "repositories.yaml").exists():
            return parent
    return Path.cwd().resolve()


PROJECT_ROOT = _find_project_root()


class RepositorySpec(BaseModel):
    """Supported repository configuration from configs/repositories.yaml."""

    id: str
    name: str
    display_name: str
    url: str
    language: str
    license: str
    description: str
    default_ref: str
    recommended_refs: List[str] = Field(default_factory=list)
    package_manager: str
    install_command: str
    test_framework: str
    test_command: str
    source_dirs: List[str] = Field(default_factory=list)
    test_dirs: List[str] = Field(default_factory=list)
    docker_base_image: str
    system_packages: List[str] = Field(default_factory=list)
    python_test_deps: List[str] = Field(default_factory=list)


class ProviderSpec(BaseModel):
    """Model provider specification from configs/models.yaml."""

    display_name: str
    base_url: str
    api_key_env: str
    default_model: str
    available_models: List[str] = Field(default_factory=list)


class AgentRoleModelConfig(BaseModel):
    """Per-agent model configuration."""

    description: str
    provider: str
    model: str
    temperature: float = 0.2
    max_tokens: int = 4096
    timeout_seconds: int = 120
    max_retries: int = 3


class ModelsConfig(BaseModel):
    """Top-level models configuration."""

    providers: Dict[str, ProviderSpec] = Field(default_factory=dict)
    agent_roles: Dict[str, AgentRoleModelConfig] = Field(default_factory=dict)


class Settings(BaseSettings):
    """Application runtime settings backed by environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    genix_database_url: str = Field(
        default=f"sqlite:///{(PROJECT_ROOT / 'workspace' / 'genix.db').as_posix()}"
    )
    genix_workspace_dir: Path = Field(default=PROJECT_ROOT / "workspace")
    genix_config_dir: Path = Field(default=PROJECT_ROOT / "configs")

    genix_host: str = "0.0.0.0"
    genix_port: int = 8000
    genix_cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    genix_default_provider: str = "openai"
    genix_default_model: str = "gpt-4o"
    genix_llm_base_url: str = ""
    genix_llm_api_key: str = ""

    genix_subprocess_timeout: int = 300
    genix_test_timeout: int = 600
    genix_harbor_timeout: int = 900
    genix_max_repair_attempts: int = 3

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.genix_cors_origins.split(",") if o.strip()]

    @property
    def repositories_dir(self) -> Path:
        return self.genix_workspace_dir / "repositories"

    @property
    def runs_dir(self) -> Path:
        return self.genix_workspace_dir / "runs"

    @property
    def generated_tasks_dir(self) -> Path:
        return self.genix_workspace_dir / "generated_tasks"

    def ensure_workspace_dirs(self) -> None:
        self.genix_workspace_dir.mkdir(parents=True, exist_ok=True)
        self.repositories_dir.mkdir(parents=True, exist_ok=True)
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.generated_tasks_dir.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    env_file = PROJECT_ROOT / ".env"
    if env_file.exists():
        load_dotenv(dotenv_path=env_file, override=False)
    settings = Settings()
    if not settings.genix_workspace_dir.is_absolute():
        settings.genix_workspace_dir = (PROJECT_ROOT / settings.genix_workspace_dir).resolve()
    if not settings.genix_config_dir.is_absolute():
        settings.genix_config_dir = (PROJECT_ROOT / settings.genix_config_dir).resolve()
    settings.ensure_workspace_dirs()
    return settings


def load_repositories_config(config_dir: Optional[Path] = None) -> Dict[str, RepositorySpec]:
    cfg_dir = config_dir or get_settings().genix_config_dir
    raw: Dict[str, Any] = yaml.safe_load((cfg_dir / "repositories.yaml").read_text(encoding="utf-8"))
    repos = raw.get("repositories", {})
    return {repo_id: RepositorySpec(**spec) for repo_id, spec in repos.items()}


def load_models_config(config_dir: Optional[Path] = None) -> ModelsConfig:
    cfg_dir = config_dir or get_settings().genix_config_dir
    raw: Dict[str, Any] = yaml.safe_load((cfg_dir / "models.yaml").read_text(encoding="utf-8"))
    return ModelsConfig(**raw)
