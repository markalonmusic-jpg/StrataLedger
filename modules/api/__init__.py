"""The API layer (plan section 3A): the one way the front end reaches the services.

registry.py lists every action; dispatcher.py runs a call (session, session_epoch, request ids, the bounded pool,
typed errors); actions.py holds the built actions, thin adapters over modules/services. This package imports only
the services and the standard library (static rule, tests/test_static_api.py), and holds no business logic.
"""
