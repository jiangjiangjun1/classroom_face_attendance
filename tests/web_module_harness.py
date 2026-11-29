from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
ADMIN_STATIC = REPOSITORY_ROOT / "app" / "static" / "admin"


def node_harness_command(harness_name: str = "harness.mjs") -> list[str]:
    """Return the portable Node command used for a staged ES module harness."""
    return ["node", harness_name]


def run_web_module_harness(module_name: str, harness: str) -> dict:
    """Run a harness against staged production JavaScript as a native ES module."""
    with tempfile.TemporaryDirectory(prefix="teacher-web-") as temp_dir:
        module_dir = Path(temp_dir)
        for source_name in (module_name, "app.js"):
            shutil.copyfile(
                ADMIN_STATIC / source_name,
                module_dir / source_name,
            )
        (module_dir / "package.json").write_text(
            '{"type":"module"}\n',
            encoding="utf-8",
        )
        harness_name = "harness.mjs"
        (module_dir / harness_name).write_text(harness, encoding="utf-8")

        result = subprocess.run(
            node_harness_command(harness_name),
            cwd=module_dir,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )

    assert result.returncode == 0, result.stderr or result.stdout
    return json.loads(result.stdout)
