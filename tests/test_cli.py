import subprocess
import sys
from pathlib import Path


def test_help():
    # Run the installed script, since that also loads every plugin
    script = Path(sys.executable).parent / "datasette-studio"
    result = subprocess.run([script, "--help"], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "Usage: datasette-studio" in result.stdout
