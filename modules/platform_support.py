"""The one place for operating-system specific calls (decision P3: Windows only in v1, code stays portable).

copy_secret_text puts a secret (the Master's recovery code) on the clipboard. On Windows it also writes three
registered clipboard formats that ASK Windows to keep the copy out of clipboard history (Win+V) and cloud sync:

    ExcludeClipboardContentFromMonitorProcessing   (present: exclude from history, sync and other monitors)
    CanIncludeInClipboardHistory                   DWORD 0
    CanUploadToCloudClipboard                      DWORD 0

HONEST LIMIT: the flags are requested, but we could not observe Windows honouring them, because clipboard history
is switched off on the development machine. A copy may still remain in clipboard history on some systems, so the
screen says so. Nothing here can remove an entry that history already holds.

Failures are quiet: if any Windows call fails, the normal Tk clipboard is used instead and only the error TYPE is
logged. The text being copied is never logged and never put in an exception message. Off Windows the functions are
the plain Tk clipboard calls. Plain ctypes, no extra package. (font_loader.py also uses ctypes for fonts and will
move here later.)

machine_protect / machine_unprotect wrap and unwrap the installation key with DPAPI (Step 1c; audit design 2.7):
machine scope (CRYPTPROTECT_LOCAL_MACHINE), so every Windows account on this computer can open the app (P1); never a
prompt (CRYPTPROTECT_UI_FORBIDDEN); and the fixed label DPAPI_ENTROPY as extra entropy, so a blob another program
wrapped does not open as ours. Machine scope means any program running on this computer can call DPAPI too: the
wrap protects the key when the files are copied elsewhere, not from software on this computer. Every failure,
off Windows included, is MachineKeyError with the fixed text MACHINE_KEY_UNAVAILABLE and no chained cause; only
the error type is logged, never the data or its detail. Services never import this module (H1): the app hands these
two functions to the key store at start-up. Buffers are zeroed before they are freed, which is best effort only:
Python keeps its own copies of bytes objects.
"""
import logging
import struct
import sys
import time
from types import SimpleNamespace

IS_WINDOWS = sys.platform == "win32"

FORMAT_EXCLUDE_MONITOR = "ExcludeClipboardContentFromMonitorProcessing"
FORMAT_CAN_INCLUDE_IN_HISTORY = "CanIncludeInClipboardHistory"
FORMAT_CAN_UPLOAD_TO_CLOUD = "CanUploadToCloudClipboard"

_CF_UNICODETEXT = 13
_GMEM_MOVEABLE = 0x0002
_OPEN_TRIES = 50              # about a second: clipboard monitors can hold it that long on a busy computer
_OPEN_WAIT_SECONDS = 0.02

_logger = logging.getLogger("strataledger.platform")

MACHINE_KEY_UNAVAILABLE = "This computer could not open its protected ledger key store."
DPAPI_ENTROPY = b"StrataLedger installation key v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x1
_CRYPTPROTECT_LOCAL_MACHINE = 0x4
PROTECT_FLAGS = _CRYPTPROTECT_UI_FORBIDDEN | _CRYPTPROTECT_LOCAL_MACHINE
UNPROTECT_FLAGS = _CRYPTPROTECT_UI_FORBIDDEN


class MachineKeyError(Exception):
    """DPAPI could not wrap or unwrap. The message is always MACHINE_KEY_UNAVAILABLE."""


def copy_secret_text(widget, text):
    """Copy text to the clipboard, asking Windows to keep it out of history and sync. Returns 'windows' or 'tk'.

    The Tk clipboard is cleared first on every path. If Tk had put text on the clipboard earlier it would keep
    serving its own cached copy and ignore a write made through the Windows API until its event loop runs.
    """
    widget.clipboard_clear()
    if IS_WINDOWS:
        try:
            if _copy_windows(text) is not False:
                return "windows"
        except Exception as error:  # noqa: BLE001  (any Windows failure falls back to the Tk clipboard)
            _logger.warning("Windows clipboard exclusion unavailable: %s", type(error).__name__)
    widget.clipboard_append(text)
    return "tk"


def read_clipboard_text(widget):
    """The text on the clipboard, or '' if there is none. Uses the Windows API on Windows.

    Tk keeps its own idea of the clipboard and can disagree with the system clipboard after a write made through
    the Windows API, so the check "does the clipboard still hold the recovery code?" must not depend on Tk.
    """
    if IS_WINDOWS:
        try:
            return _read_windows()
        except Exception as error:  # noqa: BLE001
            _logger.warning("Windows clipboard read unavailable: %s", type(error).__name__)
    try:
        return widget.clipboard_get()
    except Exception:  # noqa: BLE001  (Tk raises TclError when the clipboard is empty or not text)
        return ""


def clear_clipboard(widget):
    """Empty the clipboard (also through the Windows API on Windows, so text this module put there goes too)."""
    widget.clipboard_clear()
    if IS_WINDOWS:
        try:
            _clear_windows()
        except Exception as error:  # noqa: BLE001
            _logger.warning("Windows clipboard clear unavailable: %s", type(error).__name__)


# --- Windows implementation (ctypes is imported only here, only on Windows) --------------------------------------------------

def _api():
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterClipboardFormatW.restype = wintypes.UINT
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = wintypes.LPVOID
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    return ctypes, user32, kernel32


def _open_clipboard(user32):
    """Another program may hold the clipboard for a moment, so try a few times."""
    for _attempt in range(_OPEN_TRIES):
        if user32.OpenClipboard(None):
            return
        time.sleep(_OPEN_WAIT_SECONDS)
    raise OSError("the clipboard is busy")


def _set_data(ctypes, user32, kernel32, clipboard_format, payload):
    handle = kernel32.GlobalAlloc(_GMEM_MOVEABLE, len(payload))
    if not handle:
        raise OSError("out of memory")
    pointer = kernel32.GlobalLock(handle)
    if not pointer:
        kernel32.GlobalFree(handle)
        raise OSError("could not lock memory")
    ctypes.memmove(pointer, payload, len(payload))
    kernel32.GlobalUnlock(handle)
    if not user32.SetClipboardData(clipboard_format, handle):
        kernel32.GlobalFree(handle)         # on success Windows owns the memory
        raise OSError("could not set clipboard data")


def _copy_windows(text):
    """Write the text and the three exclusion formats. Returns True; raises OSError (without the text) on failure."""
    ctypes, user32, kernel32 = _api()
    _open_clipboard(user32)
    try:
        if not user32.EmptyClipboard():
            raise OSError("could not empty the clipboard")
        _set_data(ctypes, user32, kernel32, _CF_UNICODETEXT, (text + "\0").encode("utf-16-le"))
        for name, value in ((FORMAT_EXCLUDE_MONITOR, 1), (FORMAT_CAN_INCLUDE_IN_HISTORY, 0),
                            (FORMAT_CAN_UPLOAD_TO_CLOUD, 0)):
            clipboard_format = user32.RegisterClipboardFormatW(name)
            if not clipboard_format:
                raise OSError("could not register a clipboard format")
            _set_data(ctypes, user32, kernel32, clipboard_format, struct.pack("<I", value))
    finally:
        user32.CloseClipboard()
    return True


def _read_windows():
    ctypes, user32, kernel32 = _api()
    user32.IsClipboardFormatAvailable.argtypes = [ctypes.c_uint]
    user32.GetClipboardData.argtypes = [ctypes.c_uint]
    user32.GetClipboardData.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    _open_clipboard(user32)
    try:
        if not user32.IsClipboardFormatAvailable(_CF_UNICODETEXT):
            return ""
        handle = user32.GetClipboardData(_CF_UNICODETEXT)
        if not handle:
            return ""
        pointer = kernel32.GlobalLock(handle)
        if not pointer:
            return ""
        try:
            return ctypes.wstring_at(pointer)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def _clear_windows():
    _ctypes, user32, _kernel32 = _api()
    _open_clipboard(user32)
    try:
        if not user32.EmptyClipboard():
            raise OSError("could not empty the clipboard")
    finally:
        user32.CloseClipboard()


# --- DPAPI: the machine wrap of the installation key --------------------------------------------------------------

def machine_protect(data):
    """Wrap bytes with DPAPI in machine scope. Returns the blob; raises MachineKeyError."""
    return _dpapi("protect", data, PROTECT_FLAGS)


def machine_unprotect(blob):
    """Unwrap a blob made by machine_protect on this computer. Returns the bytes; raises MachineKeyError."""
    return _dpapi("unprotect", blob, UNPROTECT_FLAGS)


def _dpapi(direction, data, flags):
    if not isinstance(data, bytes):
        raise TypeError("DPAPI takes bytes")
    if not data:
        raise ValueError("DPAPI needs at least one byte")
    if not IS_WINDOWS:
        raise MachineKeyError(MACHINE_KEY_UNAVAILABLE)
    try:
        return _call_dpapi(direction, data, DPAPI_ENTROPY, flags)
    except Exception as error:  # noqa: BLE001  (one fixed error; the detail could name the data)
        _logger.warning("DPAPI %s failed: %s", direction, type(error).__name__)
        raise MachineKeyError(MACHINE_KEY_UNAVAILABLE) from None


def _call_dpapi(direction, data, entropy, flags):
    """CryptProtectData or CryptUnprotectData. Raises OSError with the Windows error number only."""
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    function = crypt32.CryptProtectData if direction == "protect" else crypt32.CryptUnprotectData
    function.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.POINTER(Blob), ctypes.c_void_p,
                         ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    function.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    data_buffer = ctypes.create_string_buffer(data, len(data))
    entropy_buffer = ctypes.create_string_buffer(entropy, len(entropy))
    data_in = Blob(len(data), ctypes.cast(data_buffer, ctypes.POINTER(ctypes.c_char)))
    entropy_in = Blob(len(entropy), ctypes.cast(entropy_buffer, ctypes.POINTER(ctypes.c_char)))
    out = Blob()
    try:
        if not function(ctypes.byref(data_in), None, ctypes.byref(entropy_in), None, None, flags, ctypes.byref(out)):
            raise OSError(f"Windows error {ctypes.get_last_error()}")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            ctypes.memset(out.pbData, 0, out.cbData)
            kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))
    finally:
        ctypes.memset(data_buffer, 0, len(data))


# The machine wrap the app hands to the key store at start-up and at first run (services never import this module).
DPAPI = SimpleNamespace(protect=machine_protect, unprotect=machine_unprotect)


# --- HA8: who can change the program folder (owner 2026-11-18) ---------------------------------------------------------
#
# Add-ons turn off when anyone but SYSTEM, Administrators or TrustedInstaller (an allow-list, owner answer M2) can
# change RESOURCE_DIR or anything under RESOURCE_DIR\addons (the service asks about every folder and file, M1). The
# owner and DACL are read (not this process's own access or token), so the user's own account counts even when the
# process is elevated (M3), and an administrator on a properly installed folder keeps add-ons. An allow entry counts
# when it carries any right below. Inherit-only entries count, because they reach the files inside; CREATOR OWNER
# and CREATOR GROUP on an inherit-only entry are placeholders that a child replaces with its creator's SID. Deny
# entries are not subtracted (a stricter reading). Owning it counts (an owner can always rewrite its permissions).
# An empty (NULL) DACL is open to Everyone. If anything cannot be read, it counts as open and only the error type
# is logged.

ACCESS_ALLOWED, ACCESS_DENIED, ACCESS_ALLOWED_CALLBACK = 0, 1, 9
ADMIN_SIDS = ("S-1-5-18", "S-1-5-32-544",                                   # SYSTEM, Administrators
              "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464")   # TrustedInstaller
CREATOR_SIDS = ("S-1-3-0", "S-1-3-1")                                       # CREATOR OWNER, CREATOR GROUP
INHERIT_ONLY = 0x08
EVERYONE_SID = "S-1-1-0"
# write data / add file, append / add subfolder, write EA, delete child, write attributes, DELETE, WRITE_DAC,
# WRITE_OWNER, GENERIC_ALL, GENERIC_WRITE
CHANGE_RIGHTS = (0x0002 | 0x0004 | 0x0010 | 0x0040 | 0x0100 | 0x00010000 | 0x00040000 | 0x00080000 | 0x10000000
                 | 0x40000000)
_ALLOW_TYPES = (ACCESS_ALLOWED, ACCESS_ALLOWED_CALLBACK)
_UNPARSED_ALLOW_TYPES = (5, 11)          # ACCESS_ALLOWED_OBJECT, ACCESS_ALLOWED_CALLBACK_OBJECT (step-reviewer L1)


def _placeholder(entry):
    return entry.sid in CREATOR_SIDS and bool(entry.flags & INHERIT_ONLY)


def non_admin_writers(acl):
    """Who, outside SYSTEM, Administrators and TrustedInstaller, can change a folder or file, given its ACL (owner,
    entries: type, flags, mask, sid; entries None for a NULL DACL). Empty means only those three can change it."""
    if acl.entries is None:
        return [EVERYONE_SID]
    found = []
    if acl.owner not in ADMIN_SIDS:
        found.append(acl.owner or "no owner")
    for entry in acl.entries:
        if entry.type in _UNPARSED_ALLOW_TYPES:            # read without mask or SID: never treated as harmless
            found.append(f"an allow entry of type {entry.type}")
        elif entry.type in _ALLOW_TYPES and entry.mask & CHANGE_RIGHTS and entry.sid not in ADMIN_SIDS \
                and not _placeholder(entry) and entry.sid not in found:
            found.append(entry.sid)
    return found


def folder_open_to_non_admins(path, acl_reader=None):
    """True if anyone outside SYSTEM, Administrators and TrustedInstaller can change the folder or file, or if its
    permissions cannot be read (fail closed). The add-on service gets this function from the app at start-up
    (services never import this module, H1)."""
    try:
        writers = non_admin_writers((acl_reader or read_folder_acl)(path))
    except Exception as error:  # noqa: BLE001  (any failure to read counts as open)
        _logger.error("program folder permissions could not be read: %s", type(error).__name__)
        return True
    if writers:
        _logger.error("program folder %s can be changed by %s", path, ", ".join(writers))
    return bool(writers)


def _advapi():
    import ctypes
    from ctypes import wintypes
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    pointer = ctypes.POINTER(ctypes.c_void_p)
    advapi32.GetNamedSecurityInfoW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, wintypes.DWORD, pointer, pointer,
                                               pointer, pointer, pointer]
    advapi32.GetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi32.GetAclInformation.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_int]
    advapi32.GetAclInformation.restype = wintypes.BOOL
    advapi32.GetAce.argtypes = [ctypes.c_void_p, wintypes.DWORD, pointer]
    advapi32.GetAce.restype = wintypes.BOOL
    advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.LPWSTR)]
    advapi32.ConvertSidToStringSidW.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    return ctypes, wintypes, advapi32, kernel32


def _sid_text(ctypes, wintypes, advapi32, kernel32, sid):
    text = wintypes.LPWSTR()
    if not advapi32.ConvertSidToStringSidW(sid, ctypes.byref(text)):
        raise OSError(f"Windows error {ctypes.get_last_error()}")
    try:
        return text.value
    finally:
        kernel32.LocalFree(ctypes.cast(text, ctypes.c_void_p))


def read_folder_acl(path):
    """A folder's or file's owner SID and DACL entries (type, flags, mask, sid); entries None for a NULL DACL.
    Raises OSError (a missing path included) or, off Windows, NotImplementedError."""
    import os
    if not IS_WINDOWS:
        raise NotImplementedError("folder permissions are read on Windows only (P3)")
    if not os.path.exists(path):
        raise OSError(f"not found: {path}")
    ctypes, wintypes, advapi32, kernel32 = _advapi()
    se_file_object, owner_info, dacl_info, acl_size_information = 1, 0x1, 0x4, 2
    owner, dacl, descriptor = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    status = advapi32.GetNamedSecurityInfoW(path, se_file_object, owner_info | dacl_info, ctypes.byref(owner), None,
                                            ctypes.byref(dacl), None, ctypes.byref(descriptor))
    if status != 0:
        raise OSError(f"Windows error {status}")
    try:
        owner_sid = _sid_text(ctypes, wintypes, advapi32, kernel32, owner) if owner.value else None
        if not dacl.value:
            return SimpleNamespace(owner=owner_sid, entries=None)

        class SizeInfo(ctypes.Structure):
            _fields_ = [("AceCount", wintypes.DWORD), ("AclBytesInUse", wintypes.DWORD),
                        ("AclBytesFree", wintypes.DWORD)]
        info = SizeInfo()
        if not advapi32.GetAclInformation(dacl, ctypes.byref(info), ctypes.sizeof(info), acl_size_information):
            raise OSError(f"Windows error {ctypes.get_last_error()}")
        entries = []
        for index in range(info.AceCount):
            ace = ctypes.c_void_p()
            if not advapi32.GetAce(dacl, index, ctypes.byref(ace)):
                raise OSError(f"Windows error {ctypes.get_last_error()}")
            ace_type, flags = struct.unpack("<BB", ctypes.string_at(ace.value, 2))
            if ace_type not in (ACCESS_ALLOWED, ACCESS_DENIED, ACCESS_ALLOWED_CALLBACK):
                entries.append(SimpleNamespace(type=ace_type, flags=flags, mask=0, sid=""))   # object ACEs: AD only
                continue
            (mask,) = struct.unpack("<I", ctypes.string_at(ace.value + 4, 4))
            sid = _sid_text(ctypes, wintypes, advapi32, kernel32, ctypes.c_void_p(ace.value + 8))
            entries.append(SimpleNamespace(type=ace_type, flags=flags, mask=mask, sid=sid))
        return SimpleNamespace(owner=owner_sid, entries=entries)
    finally:
        kernel32.LocalFree(descriptor)


# --- Windows Credential Manager: the AI assistant's API key (owner A20-Q1; AI lane step 2) ----------------------------
#
# The AI key lives in Credential Manager for this Windows user on this computer (persist LOCAL_MACHINE: kept across
# sign-ins, never roamed to other computers), never in the company file, a backup, a log or the audit log. Generic
# credentials, one target per company, chosen by the caller (modules/ai/ai_key.py). Every failure, off Windows
# included, is CredentialStoreError with the fixed text CREDENTIAL_STORE_UNAVAILABLE and no chained cause; only the
# error type or the Windows error number is logged, never the secret or the target. Callers never import this module
# from services (H1): the app hands these functions over at start-up.

CREDENTIAL_STORE_UNAVAILABLE = "This computer's credential store could not be used."
_CRED_TYPE_GENERIC = 1
_CRED_PERSIST_LOCAL_MACHINE = 2
_ERROR_NOT_FOUND = 1168
_CRED_MAX_BLOB = 2560


class CredentialStoreError(Exception):
    """Credential Manager could not read, write or delete. The message is always CREDENTIAL_STORE_UNAVAILABLE."""


def credential_read(target):
    """The secret text stored under `target`, or None when there is none. Raises CredentialStoreError."""
    return _credential("read", target)


def credential_write(target, secret):
    """Store `secret` (text) under `target`, replacing any earlier one. Raises CredentialStoreError."""
    if not isinstance(secret, str) or not secret:
        raise ValueError("The secret must be non-empty text")
    if len(secret.encode("utf-8")) > _CRED_MAX_BLOB:
        raise ValueError("The secret is too long for the credential store")
    _credential("write", target, secret)


def credential_delete(target):
    """Remove the secret under `target`. Returns False when there was none. Raises CredentialStoreError."""
    return _credential("delete", target)


def _credential(action, target, secret=None):
    if not isinstance(target, str) or not target or len(target) > 256:
        raise ValueError("The credential target must be text of 1 to 256 characters")
    if not IS_WINDOWS:
        raise CredentialStoreError(CREDENTIAL_STORE_UNAVAILABLE)
    try:
        return _call_credential(action, target, secret)
    except Exception as error:  # noqa: BLE001  (one fixed error; the detail could name the secret)
        _logger.warning("credential %s failed: %s", action, type(error).__name__)
        raise CredentialStoreError(CREDENTIAL_STORE_UNAVAILABLE) from None


def _call_credential(action, target, secret):
    """CredReadW, CredWriteW or CredDeleteW. Raises OSError with the Windows error number only."""
    import ctypes
    from ctypes import wintypes

    class Credential(ctypes.Structure):
        _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                    ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME),
                    ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_char)),
                    ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                    ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    if action == "read":
        advapi32.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                       ctypes.POINTER(ctypes.POINTER(Credential))]
        advapi32.CredReadW.restype = wintypes.BOOL
        advapi32.CredFree.argtypes = [ctypes.c_void_p]
        advapi32.CredFree.restype = None
        found = ctypes.POINTER(Credential)()
        if not advapi32.CredReadW(target, _CRED_TYPE_GENERIC, 0, ctypes.byref(found)):
            number = ctypes.get_last_error()
            if number == _ERROR_NOT_FOUND:
                return None
            raise OSError(f"Windows error {number}")
        try:
            blob = found.contents
            return ctypes.string_at(blob.CredentialBlob, blob.CredentialBlobSize).decode("utf-8")
        finally:
            advapi32.CredFree(found)
    if action == "write":
        advapi32.CredWriteW.argtypes = [ctypes.POINTER(Credential), wintypes.DWORD]
        advapi32.CredWriteW.restype = wintypes.BOOL
        data = secret.encode("utf-8")
        buffer = ctypes.create_string_buffer(data, len(data))
        credential = Credential(Type=_CRED_TYPE_GENERIC, TargetName=target, CredentialBlobSize=len(data),
                                CredentialBlob=ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)),
                                Persist=_CRED_PERSIST_LOCAL_MACHINE)
        try:
            if not advapi32.CredWriteW(ctypes.byref(credential), 0):
                raise OSError(f"Windows error {ctypes.get_last_error()}")
        finally:
            ctypes.memset(buffer, 0, len(data))
        return None
    advapi32.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
    advapi32.CredDeleteW.restype = wintypes.BOOL
    if not advapi32.CredDeleteW(target, _CRED_TYPE_GENERIC, 0):
        number = ctypes.get_last_error()
        if number == _ERROR_NOT_FOUND:
            return False
        raise OSError(f"Windows error {number}")
    return True


# The credential calls the app hands to the AI key store at start-up (modules/ai/ai_key.py never imports this module).
CREDENTIALS = SimpleNamespace(read=credential_read, write=credential_write, delete=credential_delete)
