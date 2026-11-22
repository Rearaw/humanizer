import json
import os


class StateStore:
    def __init__(self, path: str):
        self.path = path
        self._data = {"hash": "", "index": 0}

    def begin(self):
        if os.path.exists(self.path):
            try:
                with open(self.path, "r", encoding="utf-8") as f:
                    self._data = json.load(f)
            except Exception:
                self._data = {"hash": "", "index": 0}

    def get_hash(self) -> str:
        return self._data.get("hash", "")

    def set_hash(self, h: str):
        self._data["hash"] = h
        self._save()

    def get_index(self) -> int:
        return int(self._data.get("index", 0))

    def set_index(self, i: int):
        self._data["index"] = i
        self._save()

    def _save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(self._data, f)
