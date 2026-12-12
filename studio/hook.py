"""Optional Codex command hook. Discard prompts, commands and results."""

import json
import os
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from studio.observer import record_hook

    os.environ["STUDIO_HOME"] = sys.argv[1]
    record_hook(json.load(sys.stdin))
