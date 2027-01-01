from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

MB = 1_000_000


class Settings(BaseSettings):
    """Each setting is an environment variable with the same name in capital letters."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    data_dir: Path = Path("./data")
    # "none" is for one person on the own PC: everybody who reaches the page can do everything
    login: Literal["microsoft", "none"] = "microsoft"
    # Microsoft Entra ID (Azure AD). With the login, the server does not start without these two.
    aad_tenant_id: str = ""
    aad_client_id: str = ""
    aad_authority: str = "https://login.microsoftonline.com"
    # Only these user name domains may sign in, for example '["example.com"]'. Empty: the whole
    # tenant.
    aad_allowed_domains: list[str] = []
    # User names or object IDs of people who can do in every workspace what its owner can do, for
    # example '["ann@example.com"]'
    admins: list[str] = []
    session_hours: int = Field(default=12, ge=1)
    cookie_secure: bool = True  # browsers also accept such a cookie from http://localhost

    # Names that the page is opened with. Another name is refused.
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
    # Bitbucket Cloud is "bitbucket.org". For Bitbucket Data Center, the name of the server, such as
    # "bitbucket.example.com", with ":8443" if its address has a port. Empty: none.
    github_hosts: list[str] = ["github.com", "bitbucket.org"]
    # Root certificate of a company proxy that inspects HTTPS. An empty file counts as none.
    ca_file: Path | None = None

    # The Word file has at most so many rows of each table. The Excel file has all of them.
    word_rows: int = Field(default=60, ge=1)

    def check_login(self) -> None:
        """A mistake in the settings must not open a server that should have a login."""
        ids = (self.aad_tenant_id, self.aad_client_id)
        if self.login == "none" and any(ids):
            raise RuntimeError(
                "LOGIN is “none”, but there are settings for the login. Set LOGIN=microsoft, or "
                "remove AAD_TENANT_ID and AAD_CLIENT_ID."
            )
        if self.login == "microsoft" and not all(ids):
            raise RuntimeError(
                "Set AAD_TENANT_ID and AAD_CLIENT_ID for the login with Microsoft, or LOGIN=none "
                "to use it alone on your own PC, see “Login” in README.md."
            )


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
