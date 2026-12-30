"""Web-layer tests (WEBAPP.md section 8).

This directory is a package on purpose: tests/ itself is flat and already has
a test_schedule.py, so without __init__.py pytest's rootdir-based import would
collide on the basename ("import file mismatch").  As a package the modules
import as web.test_* -- unique names, and the existing flat suite collects
exactly as before.
"""