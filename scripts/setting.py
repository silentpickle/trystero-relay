"""Print one setting: setting.py TABLE KEY. config.local.toml wins over config.toml."""

import sys
import tomllib
from pathlib import Path

PROJECT = Path(__file__).parent.parent
FILES = (PROJECT / "config.local.toml", PROJECT / "config.toml")

table, key = sys.argv[1:]
tables = [tomllib.loads(file.read_text()).get(table, {}) for file in FILES if file.exists()]
value = next((found[key] for found in tables if key in found), "")
if value == "" and key == "host":
    sys.exit('config.local.toml does not say which machine: [deploy] host = "user@machine"')
print(value)
