"""Odświeża kopię bazy firm dołączoną do programu.

Użycie, po sklonowaniu https://github.com/datenanfragen/data:
    python tools/build_companies.py <folder z bazą> <data RRRR-MM-DD>
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from inbox_inventory.core import companies  # noqa: E402

if __name__ == "__main__":
    files = sorted((Path(sys.argv[1]) / "companies").glob("*.json"))
    raw = [json.loads(path.read_text(encoding="utf-8")) for path in files]
    data = companies.convert(raw, sys.argv[2])
    companies.write(companies.BUNDLED, data)
    print(f"Firm: {len(data['records'])}")
