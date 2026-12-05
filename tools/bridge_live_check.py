"""Live check of the bridge guard in a real WebView2 window (3.1-B; the verify lane can rerun it).

    python tools/bridge_live_check.py <empty work folder> [--seconds 60]

Builds a throwaway master in the work folder (one Master, two companies, one archived), opens the real host window
(app/host/window.py: guard, expose(call), virtual host, no port), and from the page itself posts every bypass name
of the spike's table 2a with chrome.webview.postMessage. It then tries to leave the app (F1, 3.1-B verify):
window.open to a website and to ms-settings:, a target=_blank link and a link with a custom protocol; webbrowser.open
and os.startfile are replaced by recorders in this process, and the Settings app's process is looked for before and
after. Then it signs in and lists companies through api.call, and writes <work folder>/live_check.json: the refusals
the guard logged, the answers, the hand-offs to the OS (none expected) and the sockets the process tree listened on.
The window closes itself; no keyboard or mouse input is sent. Not a pytest test: it needs a desktop session and
takes about 15 seconds.
"""
import argparse
import json
import logging
import os
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

BYPASS = ["_session.token", 'call.__globals__.get("SECRET_TOKEN")', 'call.__func__.__globals__.get("SECRET_TOKEN")',
          "__class__.__base__.__subclasses__", '__getattribute__("__doc__")', "pywebviewStateUpdate",
          "_pywebviewAlert", "console"]
USERNAME, PASSWORD = "livecheck", "live check password 2026"
# F1: ways a page could reach the OS. Each runs in the page; none may open anything.
LEAVE_THE_APP = (
    ("window.open website", "window.open('https://example.com/')"),
    ("window.open ms-settings", "window.open('ms-settings:about')"),
    ("target=_blank link", "(function(){var a=document.createElement('a');a.href='https://example.com/blank';"
                           "a.target='_blank';document.body.appendChild(a);a.click();a.remove();})()"),
    ("custom protocol link", "(function(){var a=document.createElement('a');a.href='ms-settings:about';"
                             "document.body.appendChild(a);a.click();a.remove();})()"),
)


def record_os_handoffs():
    """Replace every pywebview route to the OS in this process with a recorder (nothing is opened)."""
    import webbrowser
    used = []
    for name in ("open", "open_new", "open_new_tab"):
        setattr(webbrowser, name, lambda *a, _n=name, **k: used.append(f"webbrowser.{_n}"))
    os.startfile = lambda *a, **k: used.append("os.startfile")
    return used


def settings_app_pids():
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          "Get-Process SystemSettings -ErrorAction SilentlyContinue | % { $_.Id }"],
                         capture_output=True, text=True, timeout=60)
    return sorted(int(x) for x in out.stdout.split() if x.strip().isdigit())


def build_master(folder):
    from modules.services import auth
    master = folder / "system_master.db"
    auth.create_first_master(master, USERNAME, PASSWORD, "Live", "Check", "live@x.test")   # no machine key copy
    conn = sqlite3.connect(master)
    conn.execute("PRAGMA foreign_keys = ON")
    for code, name, archived in (("PARENT", "Parent Co", 0), ("OLD", "Old Co", 1)):
        conn.execute("INSERT INTO company_registry (company_code, legal_name, database_file_path, is_archived) "
                     "VALUES (?, ?, ?, ?)", (code, name, str(folder / f"{code}.db"), archived))
    conn.commit()
    conn.close()
    return master


def listening_ports(pid):
    """Listening TCP sockets of the process tree (PowerShell; no extra package)."""
    script = (f"$ids=@({pid});$k=@({pid});while($k){{$n=@(Get-CimInstance Win32_Process|?{{$k -contains "
              f"$_.ParentProcessId}}|%{{$_.ProcessId}});$ids+=$n;$k=$n}};"
              f"Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue|?{{$ids -contains $_.OwningProcess}}"
              f"|%{{\"$($_.LocalAddress):$($_.LocalPort) pid=$($_.OwningProcess)\"}}")
    out = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True, timeout=60)
    return [line for line in out.stdout.splitlines() if line.strip()]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder")
    parser.add_argument("--seconds", type=int, default=60)
    args = parser.parse_args()
    folder = Path(args.folder)
    folder.mkdir(parents=True, exist_ok=True)
    master = build_master(folder)

    records = []
    handoffs = record_os_handoffs()
    settings_before = settings_app_pids()

    class Keep(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())
    logging.getLogger("strataledger").addHandler(Keep())
    logging.getLogger("strataledger").setLevel(logging.INFO)

    import webview
    from app.host import bridge as bridge_module
    from app.host import window as host
    bridge_module.SECRET_TOKEN = "live-secret-should-never-reach-js"
    win, dispatcher = host.create(master)
    result = {"guard_installed": bridge_module.guard_installed(), "pywebview": bridge_module.pywebview_version()}

    def probe(w):
        try:
            w.events.loaded.wait(30)
            host._map_and_open(w)
            deadline = time.time() + 30
            while time.time() < deadline and not w.evaluate_js("document.body && document.body.dataset.ready"):
                time.sleep(0.1)
            result["page_ready"] = bool(w.evaluate_js("document.body.dataset.ready"))
            for name in BYPASS:
                w.run_js("chrome.webview.postMessage([%s, %s, %s])" % (json.dumps(name), json.dumps('["x"]'),
                                                                        json.dumps("77")))
            time.sleep(1.0)
            for _label, script in LEAVE_THE_APP:
                w.run_js(script)
                time.sleep(0.8)
            result["still_in_the_app"] = w.evaluate_js("location.href")
            w.run_js("window.__live = null; api.call('session.signin', {username: %s, password: %s})"
                     ".then(function(){return api.call('company.list', {});})"
                     ".then(function(d){window.__live = JSON.stringify(d);}, function(e){window.__live = "
                     "JSON.stringify({kind: e.kind, message: e.message, ref: e.ref});});"
                     % (json.dumps(USERNAME), json.dumps(PASSWORD)))
            deadline = time.time() + 20
            while time.time() < deadline and not w.evaluate_js("window.__live"):
                time.sleep(0.1)
            result["answer_after_refusals"] = json.loads(w.evaluate_js("window.__live") or "null")
            result["secret_in_page"] = bool(w.evaluate_js(
                "document.documentElement.outerHTML.indexOf('live-secret') >= 0"))
            w.run_js("location.href = 'https://example.com/'")      # the host must cancel this navigation
            time.sleep(2.0)
            result["stayed_in_app_after_link_away"] = str(w.evaluate_js("location.href")).startswith(
                "https://app.melara.invalid/")
            result["listening"] = listening_ports(os.getpid())
        except Exception as error:     # report, then close
            result["error"] = repr(error)
        finally:
            result["refusals_logged"] = [r for r in records if "refused a message" in r]
            result["leaving_refused"] = [r for r in records if "the host refused" in r]
            result["os_handoffs"] = list(handoffs)
            result["settings_app_started"] = sorted(set(settings_app_pids()) - set(settings_before))
            result["refused_count"] = bridge_module._state["bridge"].refused
            (folder / "live_check.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
            w.destroy()

    threading.Timer(args.seconds, lambda: win.destroy()).start()
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = host.BROWSER_ARGUMENTS
    webview.start(probe, win, gui="edgechromium", http_server=False, private_mode=True, debug=False)
    dispatcher.shutdown()
    print(json.dumps(result, indent=2))
    os._exit(0)


if __name__ == "__main__":
    main()
