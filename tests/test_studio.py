import html
import json
import os
import re
import signal
import sqlite3
import stat
import subprocess
import sys
import time

import httpx
import pytest

from datasette_studio.new_files import NewDatabases

COMMAND = [
    sys.executable,
    "-c",
    "from datasette_studio.cli import main; main()",
]

# Pages from Datasette and from each of the plugins
PATHS = (
    "/",
    "/blog",
    "/blog/posts",
    "/blog/posts/1",
    "/-/agent",
    "/-/apps",
    "/-/configure-fts/blog?table=posts",
    "/-/enrich/blog/posts",
    "/-/enrich/blog/posts/jinja-sandbox",
    "/-/enrich/blog/posts/quickjs",
    "/-/enrich/blog/posts/re2",
    "/blog/-/extract",
    "/-/files",
    "/-/secrets",
)


@pytest.fixture
def env(tmp_path):
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in ("DATASETTE_SECRET", "DATASETTE_INTERNAL")
    }
    return {**env, "DATASETTE_STUDIO_HOME": str(tmp_path / "home")}


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "blog.db"
    conn = sqlite3.connect(path)
    with conn:
        conn.execute("create table posts (id integer primary key, title text)")
        conn.execute("insert into posts (title) values ('Hello')")
    conn.close()
    return str(path)


@pytest.fixture
def run(env):
    def run(*args, **extra_env):
        return subprocess.run(
            [*COMMAND, *args],
            env={**env, **extra_env},
            capture_output=True,
            text=True,
            timeout=60,
        )

    return run


@pytest.fixture
def start(env, tmp_path):
    processes = []

    def start(*args):
        log = tmp_path / f"{len(processes)}.log"
        with open(log, "w") as fp:
            process = subprocess.Popen(
                [*COMMAND, *args], env=env, stdout=fp, stderr=subprocess.STDOUT
            )
        processes.append(process)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and process.poll() is None:
            match = re.search(r"(http://\S+?)/-/auth-token\?token=\w+", log.read_text())
            if match:
                try:
                    httpx.get(f"{match[1]}/-/versions.json")
                    return match[0], match[1]
                except httpx.HTTPError:
                    pass
            time.sleep(0.1)
        raise AssertionError(log.read_text())

    start.processes = processes
    yield start
    for process in processes:
        process.terminate()
        process.wait(timeout=20)


def test_help_and_version_do_not_create_home(run, tmp_path):
    for args in (("--help",), ("serve", "--help"), ("--version",), ("plugins",)):
        result = run(*args)
        assert result.returncode == 0, result.stderr
    assert not (tmp_path / "home").exists()


def test_plugins_are_installed(run):
    names = {plugin["name"] for plugin in json.loads(run("plugins").stdout)}
    assert {
        "datasette-agent",
        "datasette-apps",
        "datasette-charts",
        "datasette-files",
    } <= names


def test_home_is_private(run, db_path, tmp_path):
    result = run(db_path, "--get", "/blog/posts.json")
    assert result.returncode == 0, result.stderr
    home = tmp_path / "home"
    assert {path.name for path in home.iterdir()} >= {"secret", "internal.db", "files"}
    assert not list(home.glob(".secret-*"))
    if os.name == "posix":
        assert stat.S_IMODE(home.stat().st_mode) == 0o700
        for name in ("secret", "internal.db"):
            assert stat.S_IMODE((home / name).stat().st_mode) == 0o600


def test_options_and_environment_take_priority(run, db_path, tmp_path):
    internal = tmp_path / "other.db"
    assert run(db_path, "--get", "/", DATASETTE_INTERNAL=str(internal)).returncode == 0
    assert internal.exists()
    assert not (tmp_path / "home" / "internal.db").exists()


def test_create_token_works_with_server(run, start, db_path):
    _, base = start(db_path)
    result = run("create-token", "alice")
    assert result.returncode == 0, result.stderr
    response = httpx.get(
        f"{base}/-/actor.json",
        headers={"Authorization": f"Bearer {result.stdout.strip()}"},
    )
    assert response.json()["actor"]["id"] == "alice"


def test_two_instances(start, db_path):
    login_1, base_1 = start(db_path)
    _, base_2 = start(db_path)
    assert base_1 != base_2
    with httpx.Client(follow_redirects=True) as client:
        # Signing in to one signs you in to both, as they share a secret
        assert client.get(login_1).status_code == 200
        for base in (base_1, base_2):
            assert client.get(f"{base}/-/actor.json").json()["actor"] == {"id": "root"}
            for path in PATHS:
                assert client.get(f"{base}{path}").status_code == 200, path
            # This link is signed
            export = re.search(
                r'href="(/blog/-/export-database[^"]+)"',
                client.get(f"{base}/blog").text,
            )
            exported = client.get(base + html.unescape(export[1]))
            assert exported.content.startswith(b"SQLite format 3")
            sources = client.get(f"{base}/-/files/sources.json").json()["sources"]
            assert [source["slug"] for source in sources] == ["files"]
        assert client.get(f"{base_2}/-/actor.json").json()["actor"] == {"id": "root"}


def stop(process, signal_name="SIGINT"):
    process.send_signal(getattr(signal, signal_name))
    process.wait(timeout=20)


@pytest.mark.parametrize("change", (None, "create", "create and drop"))
def test_new_database(start, tmp_path, change):
    path = tmp_path / "new.db"
    login, base = start(str(path))
    with httpx.Client(follow_redirects=True) as client:
        client.get(login)
        for page in ("/", "/new", "/-/agent", "/-/apps", "/-/enrich/new/-/jobs"):
            assert client.get(f"{base}{page}").status_code == 200, page
        # Fails if a plugin starts adding its own tables to every database
        assert client.get(f"{base}/new.json").json()["tables"] == []
        if change:
            response = client.post(
                f"{base}/new/-/create", json={"table": "t", "row": {"id": 1}}
            )
            assert response.status_code == 201, response.text
        if change == "create and drop":
            response = client.post(f"{base}/new/t/-/drop", json={"confirm": True})
            assert response.status_code == 200, response.text
            assert path.stat().st_size
    stop(start.processes[0])
    assert path.exists() == (change == "create")


def test_default_database(start, tmp_path):
    path = tmp_path / "home" / "studio.db"
    for i in range(2):
        login, base = start()
        with httpx.Client(follow_redirects=True) as client:
            # Signing in goes straight to the database
            assert client.get(login).url == f"{base}/studio"
            assert client.get(f"{base}/").url == f"{base}/"
            if i == 1:
                client.post(
                    f"{base}/studio/-/create", json={"table": "t", "row": {"id": 1}}
                ).raise_for_status()
        stop(start.processes[i])
        # Kept even if it is empty
        assert path.exists()
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    login, base = start()
    response = httpx.get(f"{base}/studio/t.json")
    assert [row["id"] for row in response.json()["rows"]] == [1]


def test_default_database_is_only_used_without_files(run, start, db_path, tmp_path):
    for args in ((db_path,), ("-i", db_path), ("--memory",), (str(tmp_path),)):
        result = run(*args, "--get", "/-/databases.json", "--actor", '{"id": "root"}')
        assert result.returncode == 0, result.stderr
    assert not (tmp_path / "home" / "studio.db").exists()
    login, base = start(db_path)
    with httpx.Client(follow_redirects=True) as client:
        assert client.get(login).url == f"{base}/"


def test_existing_empty_database_is_kept(start, tmp_path):
    path = tmp_path / "empty.db"
    path.touch()
    start(str(path))
    stop(start.processes[0])
    assert path.exists()


@pytest.mark.skipif(os.name != "posix", reason="Uses POSIX signals")
@pytest.mark.parametrize("signal_name", ("SIGTERM", "SIGHUP"))
def test_unused_database_is_removed_after_signal(start, tmp_path, signal_name):
    path = tmp_path / "new.db"
    start(str(path))
    stop(start.processes[0], signal_name)
    assert not path.exists()


@pytest.mark.parametrize("change", (False, True))
def test_last_window_removes_unused_database(start, tmp_path, change):
    path = tmp_path / "new.db"
    start(str(path))
    login, base = start(str(path))
    stop(start.processes[0])
    # The window that created it has gone, but the other one is using it
    assert path.exists()
    if change:
        with httpx.Client(follow_redirects=True) as client:
            client.get(login)
            response = client.post(
                f"{base}/new/-/create", json={"table": "t", "row": {"id": 1}}
            )
            assert response.status_code == 201, response.text
    stop(start.processes[1])
    assert path.exists() == change
    assert not list((tmp_path / "home" / "new-databases").glob("*.lock"))


def test_unused_database_is_removed_after_crash(start, tmp_path):
    path = tmp_path / "new.db"
    start(str(path))
    start.processes[0].kill()
    start.processes[0].wait()
    assert path.exists()
    start(str(path))
    stop(start.processes[1])
    assert not path.exists()


def test_replaced_file_is_kept_after_crash(tmp_path):
    path = tmp_path / "new.db"
    crashed = NewDatabases(tmp_path / "locks")
    assert crashed.open([path])
    replacement = tmp_path / "replacement.db"
    replacement.touch()
    replacement.replace(path)
    databases = NewDatabases(tmp_path / "locks")
    assert not databases.open([path])
    databases.close()
    assert path.exists()


def test_database_in_use_by_other_program_is_kept(tmp_path):
    path = tmp_path / "new.db"
    databases = NewDatabases(tmp_path / "locks")
    databases.open([path])
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute("vacuum")
    conn.execute("begin immediate")
    conn.execute("create table t (id integer)")
    databases.close()
    conn.execute("commit")
    conn.close()
    assert path.exists()


def test_missing_files_that_are_not_created(run, tmp_path):
    for args in (
        ("instal", str(tmp_path / "ok.db")),
        (str(tmp_path / "ok.db"), str(tmp_path / "no-folder" / "x.db")),
        (str(tmp_path / "ok.db"), "--get", "/"),
    ):
        result = run(*args)
        assert result.returncode == 1
        assert "does not exist" in result.stderr
    assert not (tmp_path / "ok.db").exists()


def test_configured_file_sources_are_kept(run, db_path, tmp_path):
    root = tmp_path / "uploads"
    root.mkdir()
    config = tmp_path / "datasette.json"
    source = {"storage": "filesystem", "config": {"root": str(root)}}
    config.write_text(
        json.dumps({"plugins": {"datasette-files": {"sources": {"mine": source}}}})
    )
    result = run(
        db_path,
        "-c",
        str(config),
        "--get",
        "/-/files/sources.json",
        "--actor",
        '{"id": "root"}',
    )
    assert result.returncode == 0, result.stderr
    assert not (tmp_path / "home" / "files").exists()


def test_first_run_race(env, tmp_path):
    processes = [
        subprocess.Popen(
            [*COMMAND, "create-token", "root"],
            env=env,
            stdout=subprocess.PIPE,
            text=True,
        )
        for _ in range(6)
    ]
    assert all(process.communicate(timeout=60)[0].strip() for process in processes)
    assert all(process.returncode == 0 for process in processes)
    assert not list((tmp_path / "home").glob(".secret-*"))
