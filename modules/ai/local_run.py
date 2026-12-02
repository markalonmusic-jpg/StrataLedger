"""The ONE module in the AI package that starts a process (build prompt 11, Part A), as https.py is the one that
reaches the network. local_agent.py builds the command lines and gets these helpers injected, so its tests start no
process.

    empty_folder(file_name, file_bytes)  a new, empty temporary folder holding only a copy of the document; the folder
                                         and everything in it are deleted when the `with` block ends, failure or not
    child_environment(extra)             the child's environment: an allow-list of what a Windows program needs to
                                         start and find the person's own sign-in, plus `extra`. Nothing else is passed
                                         on, so ANTHROPIC_API_KEY, OPENAI_API_KEY, CODEX_API_KEY, any other key or token
                                         variable and any CLAUDE_* override in this process never reach the tool
    run(argv, cwd, env, stdin, timeout)  runs the command once, no shell, no window; (exit code, stdout bytes). Past
                                         `timeout` seconds the process is killed and LocalTimeout is raised
    find_command(name)                   the command's full path: on the PATH, else the documented native-install
                                         folder (~/.local/bin); None when not found

stderr is thrown away: it can hold the tool's own progress text, which is never shown or logged.
"""
import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

FOLDER_PREFIX = "melara-read-"
DOCUMENT_NAMES = {"application/pdf": "document.pdf", "image/png": "document.png", "image/jpeg": "document.jpg",
                  "image/gif": "document.gif", "image/webp": "document.webp"}
# What a Windows (or POSIX) program needs to start, reach the network through the computer's proxy, and find the
# person's own sign-in. Upper-case names; Windows environment names are not case-sensitive.
ENVIRONMENT_ALLOW_LIST = (
    "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "PATH", "TEMP", "TMP", "USERPROFILE", "HOMEDRIVE",
    "HOMEPATH", "HOME", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "USERNAME",
    "USERDOMAIN", "COMPUTERNAME", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS", "LANG", "LC_ALL",
    "XDG_CONFIG_HOME", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "CLAUDE_CONFIG_DIR", "CODEX_HOME")
NEVER_PASSED = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "CODEX_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CODEX_ACCESS_TOKEN")
assert not set(NEVER_PASSED) & set(ENVIRONMENT_ALLOW_LIST)


class LocalTimeout(Exception):
    """The command ran past its time limit and was killed."""


@contextmanager
def empty_folder(mime_type, file_bytes):
    """Yields (folder Path, document Path or None). The folder is new and empty but for the document copy; with
    `file_bytes` None (a merchant look-up, a status command) it stays empty."""
    folder = Path(tempfile.mkdtemp(prefix=FOLDER_PREFIX))
    try:
        document = None
        if file_bytes is not None:
            document = folder / DOCUMENT_NAMES.get(mime_type, "document")
            document.write_bytes(bytes(file_bytes))
        yield folder, document
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def child_environment(extra=None):
    source = {name.upper(): value for name, value in os.environ.items()}
    env = {name: source[name] for name in ENVIRONMENT_ALLOW_LIST if name in source}
    env.update(extra or {})
    for name in NEVER_PASSED:
        env.pop(name, None)
    return env


def run(argv, cwd, env, stdin, timeout):
    try:
        done = subprocess.run(list(argv), cwd=str(cwd), env=env, input=stdin, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, timeout=timeout, shell=False,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise LocalTimeout() from None          # subprocess.run has killed the process
    return done.returncode, done.stdout or b""


def find_command(name):
    found = shutil.which(name)
    if found:
        return found
    for candidate in (Path.home() / ".local" / "bin" / f"{name}.exe", Path.home() / ".local" / "bin" / name):
        if candidate.is_file():
            return str(candidate)
    return None
