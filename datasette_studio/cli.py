"""
The datasette-studio command.

This is the regular datasette command, including any commands added by plugins,
with defaults suited to working with SQLite files on your own computer.
"""

import copy
import os
import socket
import sys

import click
from click.core import ParameterSource
from click_default_group import DefaultGroup
from datasette.cli import cli as datasette_cli
from datasette.utils.sqlite import sqlite3

import datasette_studio

from .home import StudioHome
from .new_files import exit_cleanly_on_signals

DEFAULT_PORT = 8001
PORTS_TO_TRY = 100


def _port_is_free(port):
    with socket.socket() as sock:
        if os.name == "posix":
            # Otherwise a port is unavailable for a while after it is closed
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _find_port():
    for port in range(DEFAULT_PORT, DEFAULT_PORT + PORTS_TO_TRY):
        if _port_is_free(port):
            return port
    return DEFAULT_PORT


def _can_open_browser():
    # Over SSH this could start a text browser inside the terminal
    return sys.stdout.isatty() and not os.environ.get("SSH_CONNECTION")


def _studio_serve():
    original = datasette_cli.commands["serve"]
    command = copy.copy(original)
    command.params = [
        *original.params,
        click.Option(
            ["--no-open"], is_flag=True, help="Do not open Datasette in a web browser"
        ),
    ]
    command.help = (
        "Explore and edit SQLite database files in your web browser\n\n"
        "Opens ~/.datasette/studio.db if you do not specify any files.\n\n"
        "Signs you in as root, opens a browser and picks an unused port. Saved "
        "queries, conversations and uploaded files are kept in ~/.datasette/"
    )

    @click.pass_context
    def serve(ctx, no_open, **options):
        def not_specified(name):
            return ctx.get_parameter_source(name) is ParameterSource.DEFAULT

        if options["reload"]:
            # Must start first, as datasette would run its own command instead
            import hupper

            hupper.start_reloader("datasette_studio.cli.main")
        home = datasette_studio.active_home
        if not (options["files"] or options["immutable"] or options["memory"]):
            options["files"] = (home.default_database(),)
        new_databases = home.new_databases()
        if not options["get"]:
            try:
                may_remove = new_databases.open(
                    options["files"], create=not options["create"]
                )
            except (OSError, sqlite3.Error) as ex:
                raise click.ClickException(
                    f"Could not use {new_databases.directory}: {ex}"
                ) from ex
            if may_remove:
                exit_cleanly_on_signals()
        if not_specified("internal"):
            options["internal"] = home.internal_database()
        if not_specified("secret"):
            options["secret"] = home.secret()
        if not_specified("root"):
            options["root"] = True
        if not_specified("open_browser"):
            options["open_browser"] = _can_open_browser()
        if no_open:
            options["open_browser"] = False
        if not_specified("port") and not options["uds"] and not options["get"]:
            options["port"] = _find_port()
        try:
            return original.callback(**options)
        finally:
            new_databases.close()

    command.callback = serve
    return command


def _with_default(name, parameter, get_default):
    """A copy of a datasette command, with a default for one parameter"""
    command = copy.copy(datasette_cli.commands[name])
    command.params = [copy.copy(param) for param in command.params]
    for param in command.params:
        if param.name == parameter:
            param.default = get_default
            param.required = False
    return command


def _build_cli():
    group = DefaultGroup(
        name="datasette-studio",
        commands=datasette_cli.commands,
        default="serve",
        default_if_no_args=True,
        help="Datasette with useful plugins, for working with your own SQLite files",
    )
    group.add_command(_studio_serve(), "serve")
    group.add_command(
        _with_default(
            "create-token", "secret", lambda: datasette_studio.active_home.secret()
        ),
        "create-token",
    )
    return click.version_option(package_name="datasette-studio")(group)


cli = _build_cli()


def main():
    datasette_studio.active_home = StudioHome()
    cli(prog_name="datasette-studio")
