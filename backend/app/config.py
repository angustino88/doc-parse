from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

MB = 1_000_000


class Settings(BaseSettings):
    """Each setting is an environment variable with the same name in capital letters."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    data_dir: Path = Path("./data")
    # Names that the page is opened with. Another name is refused: there is no login, and a foreign
    # web page could otherwise give itself the address of this server and read everything.
    allowed_hosts: list[str] = ["localhost", "127.0.0.1"]
    # Projects that are read at the same time. Each needs a CPU core and some hundred MB.
    workers: int = Field(default=2, ge=1)

    max_upload_bytes: int = 1000 * MB  # of one project, as it is sent
    max_unpacked_bytes: int = 4000 * MB  # of the useful files in it
    max_file_bytes: int = 200 * MB
    max_files: int = 100_000

    # Versions from before a refresh that each project keeps. A file that did not change needs no
    # room again. With 0, a refresh keeps nothing.
    keep_versions: int = Field(default=10, ge=0)

    # Servers with source code. All others are refused, so that nobody can use this server to reach
    # addresses in the own network. For GitHub Enterprise: '["github.com", "github.example.com"]'
    github_hosts: list[str] = ["github.com"]
    # Root certificate of a company proxy that inspects HTTPS. An empty file counts as none.
    ca_file: Path | None = None

    # The Word file has at most so many rows of each table. The Excel file has all of them.
    word_rows: int = Field(default=60, ge=1)


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def use_settings(settings: Settings) -> None:
    """For the processes that do the work: they get the settings of the server."""
    global _settings
    _settings = settings
