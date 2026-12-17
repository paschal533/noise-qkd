"""The key store: the file a BB84 side writes and its key manager reads.

The format is the ETSI GS QKD 014 key container, `{"keys": [{"key_ID", "key"}]}`
with the key in base64, the same file `kme_mock.py` in `demo/`
reads. Keys are only ever appended, so an entry's position never changes.
A write replaces the file in one step, so a reader never sees half of one.

The file holds keys in the clear. This is a teaching rig.
"""

import base64
import json
import os
import uuid
from typing import Dict, List, Sequence, Tuple

KEY_BYTES = 32


def load(path: str) -> List[Dict[str, str]]:
    """The entries of a key store. A store that does not exist yet is empty."""
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        entries = json.load(f)["keys"]
    seen = set()
    for entry in entries:
        key_id = str(uuid.UUID(entry["key_ID"]))
        if key_id in seen:
            raise ValueError("duplicate key_ID in key store")
        if len(base64.b64decode(entry["key"], validate=True)) != KEY_BYTES:
            raise ValueError("a key in the key store is not 32 bytes")
        seen.add(key_id)
        entry["key_ID"] = key_id
    return entries


def append(path: str, keys: Sequence[Tuple[str, bytes]]) -> int:
    """Add keys to the store. Returns how many it now holds."""
    entries = load(path)
    for key_id, key in keys:
        if len(key) != KEY_BYTES:
            raise ValueError("a key must be 32 bytes")
        entries.append(
            {"key_ID": key_id, "key": base64.b64encode(key).decode("ascii")}
        )
    temporary = path + ".tmp"
    with open(temporary, "w", encoding="utf-8") as f:
        json.dump({"keys": entries}, f, indent=2)
        f.write("\n")
    os.replace(temporary, path)
    return len(entries)
