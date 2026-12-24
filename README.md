# datasette-studio

[![PyPI](https://img.shields.io/pypi/v/datasette-studio.svg)](https://pypi.org/project/datasette-studio/)
[![Changelog](https://img.shields.io/github/v/release/datasette/datasette-studio?include_prereleases&label=changelog)](https://github.com/datasette/datasette-studio/releases)
[![Tests](https://github.com/datasette/datasette-studio/actions/workflows/test.yml/badge.svg)](https://github.com/datasette/datasette-studio/actions/workflows/test.yml)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](https://github.com/datasette/datasette-studio/blob/master/LICENSE)

Datasette with useful plugins and defaults, for working with SQLite files on your own computer.

**Experimental alpha release**. This is an early experiment at the moment.

[Try this out in GitHub Codespaces](https://github.com/codespaces/new?repo=datasette/studio)

## Installation

This makes Datasette (currently the 1.0 alpha series) available as `datasette-studio` with a set of useful plugins pre-installed. It needs Python 3.11 or later.

Install it using [uv](https://docs.astral.sh/uv/) or [pipx](https://pipx.pypa.io/), so that it has its own isolated environment:

```bash
uv tool install datasette-studio
```

## Usage

```bash
datasette-studio my-database.db
```
This opens the database in your web browser, signed in as the `root` user who can do everything. Use `--no-open` to print the URL without opening it.

Run `datasette-studio` without any files to open `~/.datasette/studio.db`, a permanent database for anything you like. You can drop CSV files onto its page to create tables.

If `my-database.db` does not exist it will be created. It is removed again when you quit, unless it has a table or anything else in its schema.

You can run this several times at once with different files. Each one uses the next available port, starting at 8001.

It accepts the same options as [the datasette command](https://docs.datasette.io/en/latest/cli-reference.html). For help, run:
```bash
datasette-studio --help
datasette-studio serve --help
```
To list plugins, or install more:
```bash
datasette-studio plugins
datasette-studio install datasette-graphql
```

## Where things are saved

Everything is kept in `~/.datasette/`:

- `studio.db` is the database that is opened if you do not specify any files
- `internal.db` has saved queries, apps, agent conversations and API keys, for every database you open
- `secret` signs cookies and encrypts those API keys. If you delete it you will need to enter the keys again
- `new-databases/` keeps track of databases that will be removed if nothing is added to them
- `files/` has files uploaded using [datasette-files](https://github.com/datasette/datasette-files), unless you configure other sources

**Deleting this folder deletes any tables you have created in `studio.db`**, as well as your settings.

Set the `DATASETTE_STUDIO_HOME` environment variable to use a different folder. You can also use `--internal` and `--secret`, or their `DATASETTE_INTERNAL` and `DATASETTE_SECRET` environment variables.

## Development

```bash
uv run pytest
```
