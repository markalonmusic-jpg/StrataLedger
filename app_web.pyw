"""The webview entry point (3.1-B skeleton): the HTML front end over the API layer.

The CustomTkinter app (app_strata.pyw) stays the default until 3.1-C moves start-up here. This file imports no
CustomTkinter screen and never the test HTTP adapter (static rules in tests/test_static_api.py).
"""
import config
from modules.services import logging_setup


def main():
    try:
        logging_setup.configure_logging(config.LOG_FILE)
    except OSError:
        pass                                # 3.1-C shows the "log file could not be opened" sentence in the page
    from app.host import window
    window.run()


if __name__ == "__main__":
    main()
