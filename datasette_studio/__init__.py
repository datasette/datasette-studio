from datasette import hookimpl

from .home import FILES_SOURCE, StudioHome

# Set by the datasette-studio command. This plugin does nothing if it is
# installed alongside a regular "datasette" command.
active_home: StudioHome | None = None


@hookimpl(tryfirst=True)
def startup(datasette):
    if active_home is None:
        return
    plugins = datasette.config.setdefault("plugins", {})

    files = plugins.setdefault("datasette-files", {})
    if not files.get("sources"):
        files["sources"] = {
            FILES_SOURCE: {
                "storage": "filesystem",
                "config": {"root": str(active_home.files_directory())},
            }
        }

    # Without this datasette-secrets cannot store API keys
    plugins.setdefault("datasette-secrets", {}).setdefault(
        "encryption-key", active_home.encryption_key()
    )


def _default_database(datasette):
    """~/.datasette/studio.db, if that is the only database"""
    databases = list(datasette.databases.values())
    if active_home is None or len(databases) != 1:
        return None
    if databases[0].path != str(active_home.path / "studio.db"):
        return None
    return databases[0]


@hookimpl
def asgi_wrapper(datasette):
    """After signing in, go straight to the page where files can be dropped"""

    def wrap(app):
        async def redirect_to_default_database(scope, receive, send):
            async def wrapped_send(event):
                if event["type"] == "http.response.start" and event["status"] == 302:
                    database = _default_database(datasette)
                    if database is not None:
                        home = datasette.urls.instance().encode()
                        location = datasette.urls.database(database.name).encode()
                        event = {
                            **event,
                            "headers": [
                                (
                                    (name, location)
                                    if name.lower() == b"location" and value == home
                                    else (name, value)
                                )
                                for name, value in event["headers"]
                            ],
                        }
                await send(event)

            if scope["type"] == "http" and scope["path"] == datasette.urls.path(
                "/-/auth-token"
            ):
                await app(scope, receive, wrapped_send)
            else:
                await app(scope, receive, send)

        return redirect_to_default_database

    return wrap
