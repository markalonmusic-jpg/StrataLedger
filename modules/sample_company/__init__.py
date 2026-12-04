"""The sample company: Westline Solar & Build and its two subsidiaries, built through the services.

`builder.build(as_of, master_session)` makes the records through modules/services/ as the sample users named in the
mockup history. No SQL and no sqlite3 here (a static test enforces it). The data files in data/ were pulled out of the
mockups once by tools/extract_sample_company.py. `survey.SURVEY` lists, per record type, whether a service exists to
build it. `load` is the developer command that builds into a folder you name (never the app's own data folder).
"""
