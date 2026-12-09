#!/usr/bin/env python3
"""Check that a GitHub token is available and working, without printing it."""
import sys

from common import API, DEFAULT_CONFIG, GitHub, data_dir, get_token, read_json

cfg = dict(DEFAULT_CONFIG, **(read_json(data_dir() / "config.json", {}) or {}))
token = get_token(cfg["keychain_service"])
if not token:
    sys.exit("No token found in $GITHUB_TOKEN or the keychain entry "
             f"'{cfg['keychain_service']}'. Store one in your own terminal (see README).")
data, _ = GitHub(token).request(f"{API}/rate_limit")
core = data["resources"]["core"]
print(f"Token works: {core['remaining']}/{core['limit']} API calls left this hour.")
if core["limit"] <= 60:
    print("That is the unauthenticated limit: the token was not accepted.")
