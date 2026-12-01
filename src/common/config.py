"""The app's runtime settings, config/app.json, which the deployed package carries at the path
APP_CONFIG_PATH names."""

import json
import os


def load() -> dict:
    with open(os.environ["APP_CONFIG_PATH"]) as f:
        return json.load(f)
