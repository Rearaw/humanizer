import os


class SourceLoader:
    @staticmethod
    def load(path: str) -> str:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
        # Editors on Windows often save a UTF-8 BOM; it is not typeable.
        return text.lstrip("\ufeff")
