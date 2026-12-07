"""Settings must exist before app.py is imported (it reads them at import time)."""
import os
import sys
import tempfile
from pathlib import Path

os.environ["SENTINELIT_DATABASE_URI"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"
os.environ["SENTINELIT_SECRET_KEY"] = "test-secret-key-for-ci-only-" + "x" * 20
os.environ["SENTINELIT_ADMIN_EMAIL"] = "admin@test.local"
os.environ["SENTINELIT_ADMIN_PASSWORD"] = "a-long-test-password-1"  # noqa: S105 (test fixture)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
