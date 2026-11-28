"""Project settings, read from environment variables and a git-ignored ``.env`` file.

No setting is required: the demo, the web app and the benchmark run on committed data.
The LLM settings are only used when eligibility criteria are parsed for trials that are
not in the committed data yet.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parent.parent

LLMProvider = Literal["gemini", "openai", "vertex"]


class Settings(BaseSettings):
    """Paths and LLM settings. Empty values in the environment count as unset."""

    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    # LLM: which provider and model parse eligibility criteria.
    llm_provider: LLMProvider | None = None
    llm_model: str | None = None

    # gemini / openai: an API key.
    gemini_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None

    # vertex: a Google Cloud service-account key, as a file path or as the file's contents.
    google_application_credentials: Path | None = None
    gcp_service_account_json: SecretStr | None = None
    google_cloud_project: str | None = None
    google_cloud_location: str = "global"

    # Data snapshot: which trials are fetched, and which MeSH release they are mapped to.
    # In the environment, FOCUS_CONDITIONS is a JSON list: '["breast cancer", "melanoma"]'.
    focus_conditions: tuple[str, ...] = (
        "breast cancer",
        "non-small cell lung cancer",
        "colorectal cancer",
    )
    mesh_year: int = 2026
    # Added to the User-Agent of every download, so the data providers can reach us.
    repo_url: str | None = "https://github.com/sridhar7601/trialpath"

    data_dir: Path = REPO_ROOT / "data"
    queries_dir: Path = REPO_ROOT / "queries"
    web_dir: Path = REPO_ROOT / "web"

    @property
    def raw_dir(self) -> Path:
        """Downloaded source files. Git-ignored and rebuilt by ``make data``."""
        return self.data_dir / "raw"

    @property
    def trials_dir(self) -> Path:
        """One JSON file per study, as returned by ClinicalTrials.gov."""
        return self.raw_dir / "trials"

    @property
    def trials_manifest_path(self) -> Path:
        """What was fetched and when. Lists the studies that belong to the snapshot."""
        return self.raw_dir / "trials_manifest.json"

    @property
    def mesh_dir(self) -> Path:
        """The downloaded MeSH descriptor file."""
        return self.raw_dir / "mesh"

    @property
    def mesh_tree_path(self) -> Path:
        """The MeSH descriptors the trials use, with their ancestors. Committed."""
        return self.data_dir / "mesh_tree.json"

    @property
    def llm_cache_dir(self) -> Path:
        """Raw LLM responses, one file per request. Git-ignored."""
        return self.data_dir / "cache" / "llm"

    @property
    def criteria_dir(self) -> Path:
        """Parsed eligibility criteria, one line per trial. Committed, so no key is needed."""
        return self.data_dir / "criteria"

    @property
    def patients_dir(self) -> Path:
        """The fictional demo patients. Committed."""
        return self.data_dir / "patients"

    @property
    def patient_vectors_path(self) -> Path:
        """Search vectors of the demo patients, so the demo runs without loading the model."""
        return self.data_dir / "patient_vectors.json"

    @property
    def embedding_cache_dir(self) -> Path:
        """Trial text vectors, so a rebuild does not run the model again. Git-ignored."""
        return self.data_dir / "cache" / "embeddings"

    @property
    def seed_dir(self) -> Path:
        """The graph as rows in JSON chunks: what the browser loads, and what a fresh
        clone builds ``trialpath.rl`` from. Committed."""
        return self.web_dir / "public" / "seed"

    @property
    def graph_path(self) -> Path:
        """The single-file Relate store built by ``make graph``."""
        return self.data_dir / "trialpath.rl"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """The process-wide settings, read once."""
    return Settings()
