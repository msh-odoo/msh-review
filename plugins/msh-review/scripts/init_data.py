#!/usr/bin/env python3
"""Create the data folder ($ODOO_REVIEW_DATA or ~/odoo-review-data) with a config template."""
import shutil
from pathlib import Path

from common import data_dir

root = data_dir()
root.mkdir(parents=True, exist_ok=True)
cfg = root / "config.json"
if cfg.exists():
    print(f"Config already exists: {cfg}")
else:
    shutil.copy(Path(__file__).parent.parent / "templates" / "config.example.json", cfg)
    print(f"Created {cfg} - edit 'reviewers' and 'first_reviewer' before fetching.")
print(f"Data folder: {root}")
