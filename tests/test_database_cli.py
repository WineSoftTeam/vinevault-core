"""Direct-script imports must work without PYTHONPATH or an installed app package."""
import os
from pathlib import Path
import subprocess
import sys


def test_direct_script_bootstraps_checkout_imports():
    root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env.pop('PYTHONPATH', None)
    # run_path preserves direct-script __package__ without connecting to a DB.
    result = subprocess.run([sys.executable, '-I', '-c',
        "import runpy; ns=runpy.run_path('scripts/check_database.py'); "
        "assert 'users' in ns['registered_metadata']().tables"],
        cwd=root, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
