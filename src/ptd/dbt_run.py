"""Run dbt-core programmatically (also avoids launcher-exe policies on locked-down Windows machines)."""
from __future__ import annotations
import os
import sys
from .common import ROOT


def build(select: str | None = None) -> bool:
    from dbt.cli.main import dbtRunner
    os.chdir(ROOT / "dbt")
    args = ["build", "--profiles-dir", "."]
    if select:
        args += ["--select", select]
    res = dbtRunner().invoke(args)
    return bool(res.success)


if __name__ == "__main__":
    sys.exit(0 if build(*sys.argv[1:2]) else 1)
