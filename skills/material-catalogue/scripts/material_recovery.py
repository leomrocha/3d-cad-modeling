"""Material recovery operations."""
from __future__ import annotations
from pathlib import Path
from tempfile import NamedTemporaryFile
from contextlib import closing
import os
import sqlite3


def _copy_database(source: Path, destination: Path) -> None:
    if __package__:
        from .material_catalogue_store import StoreError, _check_database, _index_history, _open_readonly
    else:
        from material_catalogue_store import StoreError, _check_database, _index_history, _open_readonly
    with NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
        temporary = Path(stream.name)
    try:
        with closing(_open_readonly(source)) as original, closing(sqlite3.connect(temporary)) as copy:
            original.execute("BEGIN")
            _check_database(original)
            original.backup(copy)
            _check_database(copy)
            if not _index_history(copy):
                raise StoreError("No reviewed records to recover")
        journal = destination.with_name(destination.name + "-journal")
        if journal.exists():
            # A corrupt database can leave a journal SQLite cannot replay. Preserve it
            # separately so it cannot be applied to the restored database.
            os.replace(journal, temporary.with_name(temporary.name + "-previous-journal"))
        os.replace(temporary, destination)
    except (sqlite3.Error, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise StoreError(f"Cannot restore catalogue database from {source}: {exc}") from exc
    finally:
        temporary.unlink(missing_ok=True)


def _settle_journal(path: Path) -> None:
    if not path.with_name(path.name + "-journal").exists():
        return
    try:
        with closing(sqlite3.connect(f"{path.as_uri()}?mode=rw", uri=True)) as connection:
            connection.execute("PRAGMA schema_version").fetchone()
    except sqlite3.Error:
        # A corrupt copy remains a recovery target rather than a recovery source.
        return


def _recovery_history(path: Path) -> frozenset[tuple[str, ...]] | None:
    if __package__:
        from .material_catalogue_store import _check_database, _index_history, _open_readonly
    else:
        from material_catalogue_store import _check_database, _index_history, _open_readonly
    try:
        with closing(_open_readonly(path)) as connection:
            connection.execute("BEGIN")
            _check_database(connection)
            return _index_history(connection) or None
    except (sqlite3.Error, OSError, KeyError, TypeError, ValueError, AttributeError):
        return None


def recover_record_index(destination: Path) -> Path:
    """Repair the primary index or refresh its recovery copy from a valid primary."""
    if __package__:
        from .material_catalogue_store import StoreError, _BACKUP, _INDEX, _private_path, _write_lock
    else:
        from material_catalogue_store import StoreError, _BACKUP, _INDEX, _private_path, _write_lock
    with _write_lock(destination):
        path = _private_path(destination, _INDEX)
        backup = _private_path(destination, _BACKUP)
        for copy in (path, backup):
            _settle_journal(copy)
        primary_history = _recovery_history(path)
        backup_history = _recovery_history(backup)
        if primary_history is None and backup_history is None:
            raise StoreError(f"No valid reviewed index is available at {path} or {backup}")
        if primary_history is None or backup_history is not None and primary_history < backup_history:
            _copy_database(backup, path)
            return path
        if backup_history is not None and not backup_history <= primary_history:
            raise StoreError("Primary and recovery indexes have divergent review histories. Both copies were kept.")
        _copy_database(path, backup)
        return backup
