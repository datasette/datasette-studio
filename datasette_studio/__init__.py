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
