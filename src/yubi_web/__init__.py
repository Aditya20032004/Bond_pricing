"""Web layer for yubi-bond (WEBAPP.md section 1).

FastAPI application factory + route groups.  The engine stays untouched and
is called through its public API only (spec.py, pricing.py, solver.py,
schedule.py, risk.py, and the registry modules).
"""