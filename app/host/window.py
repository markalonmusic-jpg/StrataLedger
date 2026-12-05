"""The desktop host: one WebView2 window over the API layer (3.1-B skeleton; spike notes 2a-2g, "No network port").

* The guard is installed before the window exists (app/host/bridge.py); the window exposes only `call`.
* No network port: the window starts from a boot string (`html=`), never a relative or local `url=` (that would
  start pywebview's HTTP server on 127.0.0.1), `http_server=False`, `ALLOW_FILE_URLS` False, no remote debugging
  port. The pages are served from the app's web folder through WebView2's virtual-host mapping, which is not a
  server: requests to https://APP_HOST/ never leave the process.
* Nothing reaches the OS: navigation outside the app is cancelled, any protocol, and new windows (window.open,
  target=_blank) are refused by the guard; OPEN_EXTERNAL_LINKS_IN_BROWSER is off.
* Dialogs (files by id) and progress events reach the webview only from worker threads, never the UI thread.

3.1-C adds the WebView2 runtime check, the start-up service, the splash and the close checkpoint.
"""
import json
import logging
import os

import config
from app.host import bridge as bridge_module
from modules.api.dispatcher import Dispatcher

APP_HOST = bridge_module.APP_HOST
START_PAGE = "index.html"
WEB_DIR = os.path.join(config.RESOURCE_DIR, "app", "web")
BOOT_HTML = "<!doctype html><meta charset=\"utf-8\"><title>%s</title><body>Starting...</body>"
# WebView2 switches (owner 12/05 01:45 item 2; measured in the spike notes' 3.1-B addendum). The environment variable
# replaces pywebview's own AdditionalBrowserArguments, so its ElasticOverscroll switch is repeated here; Chromium reads
# only one --disable-features, so the features share it.
BROWSER_ARGUMENTS = ("--disable-features=ElasticOverscroll,msSmartScreenProtection "
                     "--disable-background-networking --disable-component-update --disable-domain-reliability")

_logger = logging.getLogger("strataledger.host")


class WebviewDialogs:
    """The dialog port for files by id (modules/api/files.py), on the window's native dialogs."""

    def __init__(self, window):
        self._window = window

    def choose_open(self, file_types):
        import webview
        chosen = self._window.create_file_dialog(webview.FileDialog.OPEN, file_types=file_types)
        return chosen[0] if chosen else None

    def choose_save(self, suggested_name, file_types):
        import webview
        chosen = self._window.create_file_dialog(webview.FileDialog.SAVE, save_filename=suggested_name,
                                                 file_types=file_types)
        if isinstance(chosen, (list, tuple)):
            return chosen[0] if chosen else None
        return chosen or None


def _map_and_open(window):
    """On the UI thread: serve the web folder under APP_HOST (no server) and open the start page."""
    from System import Action
    from Microsoft.Web.WebView2.Core import CoreWebView2HostResourceAccessKind

    def go():
        core = window.native.browser.webview.CoreWebView2
        core.SetVirtualHostNameToFolderMapping(APP_HOST, WEB_DIR, CoreWebView2HostResourceAccessKind.Deny)
        # UI thread: these only read the address, cancel and hand the log line off, never wait
        core.NavigationStarting += bridge_module.on_navigation_starting
        core.FrameNavigationStarting += bridge_module.on_navigation_starting
        core.Navigate(f"https://{APP_HOST}/{START_PAGE}")
    window.native.Invoke(Action(go))


def create(master_db_path=None):
    """Create the dispatcher, the guard and the window. Returns (window, dispatcher)."""
    import webview

    dispatcher = Dispatcher(master_db_path or config.MASTER_DB_PATH)
    bridge = bridge_module.install_guard(dispatcher)
    webview.settings["ALLOW_FILE_URLS"] = False
    # window.open and target=_blank load in this view (where navigation outside the app is cancelled), never in the
    # browser or os.startfile (F1); the guard's new-window hook refuses them either way.
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False
    webview.settings["OPEN_DEVTOOLS_IN_DEBUG"] = False
    window = webview.create_window(config.APP_NAME, html=BOOT_HTML % config.APP_NAME, width=1200, height=800,
                                   min_size=(900, 600))
    window.expose(bridge.exposed_call())
    dispatcher.files.set_dialogs(WebviewDialogs(window))
    dispatcher.events.set_sink(lambda payload: window.run_js("window.__apiEvent && window.__apiEvent(%s)"
                                                             % json.dumps(payload)))
    window.events.closed += dispatcher.shutdown
    return window, dispatcher


def run():
    import webview

    # Assigned, not defaulted: a value already in the environment (a debugging port) must not reach the window.
    os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = BROWSER_ARGUMENTS
    window, _ = create()

    def after_start(win):
        win.events.loaded.wait(30)
        _map_and_open(win)
    webview.start(after_start, window, gui="edgechromium", http_server=False, private_mode=True, debug=False)
