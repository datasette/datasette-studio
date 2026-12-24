"""
Create databases that do not exist yet, and remove them again if unused.

Several windows can have the same new database open. For each database that we
create there is a small file in ~/.datasette/new-databases/ which every window
using that database holds a shared lock on. The last window to close can get an
exclusive lock, so it is the one that decides if the database is removed.

The operating system releases these locks even after a crash. The file is still
there, so the database can be removed after the next time that it is opened.

SQLite does the locking, because it works the same way on every platform.
"""

import hashlib
import os
import signal
import sys
from contextlib import closing, contextmanager
from pathlib import Path

import click
from datasette.utils.sqlite import sqlite3

DATABASE_SUFFIXES = {".db", ".db3", ".sqlite", ".sqlite3"}


def _connect(path, timeout):
    return closing(sqlite3.connect(path, timeout=timeout, isolation_level=None))


class NewDatabases:
    def __init__(self, directory):
        self.directory = Path(directory)
        # {path of the database: (path of its lock file, connection)}
        self._held = {}

    def open(self, files, create=True):
        """
        Create any files that are missing, and note which ones are in use.

        Returns True if close() may have something to remove.
        """
        paths = [Path(file) for file in files]
        if create:
            for path in paths:
                if not path.exists():
                    _check_can_create(path)
        # This can be the first thing created in ~/.datasette/
        self.directory.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.directory.mkdir(mode=0o700, exist_ok=True)
        with self._one_at_a_time():
            try:
                for path in paths:
                    if create and not path.exists():
                        self._create(path)
                    self._hold(path)
            except OSError as ex:
                self._remove_unused()
                raise click.ClickException(f"Could not create {path}: {ex}") from ex
        return bool(self._held)

    def close(self):
        """Remove databases we created that nothing was added to."""
        if self._held:
            try:
                with self._one_at_a_time():
                    self._remove_unused()
            except sqlite3.Error:
                # Leave them for the next time they are opened
                pass

    @contextmanager
    def _one_at_a_time(self):
        with _connect(self.directory / "mutex", timeout=10) as conn:
            conn.execute("BEGIN EXCLUSIVE")
            yield

    def _lock_path(self, path):
        # Includes the inode, in case this file is replaced by a different one
        info = path.stat()
        key = f"{os.path.realpath(path)}:{info.st_dev}:{info.st_ino}"
        return self.directory / f"{hashlib.sha256(key.encode()).hexdigest()}.lock"

    def _create(self, path):
        # SQLite treats an empty file as an empty database
        path.touch(exist_ok=False)
        self._lock_path(path).touch()
        click.echo(
            f"{path} is a new database. It will be removed when you quit, "
            "unless you add something to it",
            err=True,
        )

    def _hold(self, path):
        if not path.is_file():
            return
        lock_path = self._lock_path(path)
        path = path.absolute()
        if not lock_path.exists() or path in self._held:
            # We did not create this, so it will never be removed
            return
        conn = sqlite3.connect(lock_path, isolation_level=None)
        # Reading in a transaction keeps a shared lock until it ends
        conn.execute("BEGIN")
        conn.execute("SELECT count(*) FROM sqlite_master").fetchone()
        self._held[path] = (lock_path, conn)

    def _remove_unused(self):
        for path, (lock_path, conn) in self._held.items():
            conn.close()
            try:
                with _connect(lock_path, timeout=0) as conn:
                    conn.execute("BEGIN EXCLUSIVE")
            except sqlite3.Error:
                # Another window has it open
                continue
            _remove_if_unused(path)
            lock_path.unlink(missing_ok=True)
        self._held = {}


def _check_can_create(path):
    # Without this check a mistyped command would become a new database
    if path.suffix.lower() not in DATABASE_SUFFIXES:
        raise click.ClickException(
            f"{path} does not exist. To create it as a database use --create"
        )
    if not path.parent.is_dir():
        raise click.ClickException(f"The folder {path.parent} does not exist")


def exit_cleanly_on_signals():
    """Make sure that NewDatabases.close() is called, however Datasette is stopped"""

    def replace(name, handler):
        number = getattr(signal, name, None)
        # Leave it alone if it is being ignored, for example by nohup
        if number is not None and signal.getsignal(number) is signal.SIG_DFL:
            signal.signal(number, handler)

    # The server raises this again once it has shut down
    replace("SIGTERM", lambda number, frame: sys.exit(128 + number))
    # Sent when a terminal window is closed. The server does not handle it.
    replace("SIGHUP", lambda number, frame: signal.raise_signal(signal.SIGINT))


def _is_unused(path):
    if not path.stat().st_size:
        # Opening this could be what creates its first page
        return not path.with_name(path.name + "-journal").exists()
    with closing(
        sqlite3.connect(
            f"{path.as_uri()}?mode=rw", uri=True, timeout=0, isolation_level=None
        )
    ) as conn:
        # Fails if anything else is using it
        conn.execute("PRAGMA locking_mode=EXCLUSIVE")
        conn.execute("BEGIN EXCLUSIVE")
        return not conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0]


def _remove_if_unused(path):
    try:
        if not _is_unused(path):
            return
        path.unlink()
    except (OSError, sqlite3.Error):
        # Already removed, or in use by a different program
        return
    click.echo(f"Removed {path.name}, as nothing was added to it", err=True)
