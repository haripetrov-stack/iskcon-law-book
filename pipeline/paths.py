"""Shared locations and the release registry. Every chain script imports its paths from here."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / 'build'
REGISTRY = ROOT / 'sources' / 'releases.json'
BUILD.mkdir(exist_ok=True)


def load_registry(path=REGISTRY):
    """The one list of GBC releases. Scripts read which text files to include, and which to exclude, only from here."""
    return json.loads(Path(path).read_text(encoding='utf-8'))
