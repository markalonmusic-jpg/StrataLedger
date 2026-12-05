"""Files by opaque file_id (spike notes 2c, section 4).

A file action opens the native dialog on the Python side, through a dialog port the transport supplies (the desktop
host's WebView2 dialogs; a test fake). The page gets back only an opaque file_id: never the bytes and never the full
path. A handler turns the id back into the path. Ids are random, live only in this process and are forgotten when
the session ends.
"""
import os
import secrets
import threading

from modules.services.errors import NotFoundError, ValidationError

FILE_ID_BYTES = 16
OPEN, SAVE = "open", "save"


class FileStore:
    def __init__(self, dialogs=None):
        self._dialogs = dialogs        # an object with choose_open(file_types) and choose_save(name, file_types)
        self._lock = threading.Lock()
        self._files = {}

    def set_dialogs(self, dialogs):
        self._dialogs = dialogs

    def choose_open(self, file_types=()):
        """Show the Open dialog; returns a file_id, or None when the person cancelled."""
        return self._register(self._require_dialogs().choose_open(tuple(file_types)), OPEN)

    def choose_save(self, suggested_name, file_types=()):
        """Show the Save dialog; returns a file_id for the chosen place, or None when the person cancelled."""
        name = os.path.basename(str(suggested_name or ""))
        return self._register(self._require_dialogs().choose_save(name, tuple(file_types)), SAVE)

    def path(self, file_id, kind=OPEN):
        """The path behind an id (Python side only). Unknown, forgotten or the wrong kind: NotFoundError."""
        with self._lock:
            entry = self._files.get(file_id) if isinstance(file_id, str) else None
        if entry is None or entry[1] != kind:
            raise NotFoundError("That file is no longer available. Choose it again.")
        return entry[0]

    def forget_all(self):
        with self._lock:
            self._files.clear()

    def _require_dialogs(self):
        if self._dialogs is None:
            raise ValidationError("Choosing a file is not available here.")
        return self._dialogs

    def _register(self, path, kind):
        if not path:
            return None
        file_id = secrets.token_hex(FILE_ID_BYTES)
        with self._lock:
            self._files[file_id] = (os.fspath(path), kind)
        return file_id
