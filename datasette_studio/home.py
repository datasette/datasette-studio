"""The ~/.datasette/ folder, where Datasette Studio keeps everything it saves."""

import base64
import hashlib
import os
import secrets
import tempfile
from pathlib import Path

import click

from .new_files import NewDatabases

FILES_SOURCE = "files"


class StudioHome:
    """Nothing is created until it is first needed."""

    def __init__(self, path=None):
        path = path or os.environ.get("DATASETTE_STUDIO_HOME") or "~/.datasette"
        self.path = Path(path).expanduser().absolute()

    def _create(self):
        try:
            self.path.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError as ex:
            raise click.ClickException(f"Could not create {self.path}: {ex}") from ex

    def secret(self) -> str:
        self._create()
        path = self.path / "secret"
        if not path.exists():
            # Link a complete file into place, so that if several instances
            # start for the first time together they all use the same secret
            fd, temporary = tempfile.mkstemp(dir=self.path, prefix=".secret-")
            try:
                with os.fdopen(fd, "w") as fp:
                    fp.write(secrets.token_hex(32))
                os.link(temporary, path)
            except FileExistsError:
                pass
            finally:
                os.unlink(temporary)
        secret = path.read_text().strip()
        if not secret:
            raise click.ClickException(f"{path} is empty. Delete it to create another")
        return secret

    def encryption_key(self) -> str:
        """Key for datasette-secrets, which stays the same if --secret is used"""
        digest = hashlib.sha256(b"datasette-secrets:" + self.secret().encode())
        return base64.urlsafe_b64encode(digest.digest()).decode()

    def internal_database(self) -> str:
        self._create()
        path = self.path / "internal.db"
        # Private even if the folder is not. SQLite treats an empty file as a
        # new database, and gives its journal files the same permissions.
        path.touch(mode=0o600, exist_ok=True)
        return str(path)

    def default_database(self) -> str:
        """Opened if no other databases are specified. Never removed."""
        self._create()
        path = self.path / "studio.db"
        path.touch(mode=0o600, exist_ok=True)
        return str(path)

    def files_directory(self) -> Path:
        self._create()
        path = self.path / "files"
        path.mkdir(mode=0o700, exist_ok=True)
        return path

    def new_databases(self) -> NewDatabases:
        return NewDatabases(self.path / "new-databases")
