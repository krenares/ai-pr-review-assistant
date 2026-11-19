"""Invoked using the existing isolated jsonschema environment; never a scan."""
import json
from pathlib import Path
import sys
from jsonschema import Draft202012Validator
schema=json.loads(Path(sys.argv[1]).read_text())
try:
    Draft202012Validator(schema).validate(json.load(sys.stdin))
except Exception:
    raise SystemExit('Result format invalid; details withheld')
