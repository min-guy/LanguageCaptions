"""Read-only dict.db service (A5.3 chain steps 1-2)."""

from .service import DictionaryService, LookupHit, default_db_path

__all__ = ["DictionaryService", "LookupHit", "default_db_path"]
