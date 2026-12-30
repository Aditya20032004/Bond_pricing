"""POST /api/ingest/validate (WEBAPP.md sections 3 and 5).

Uploads are text only: the endpoint runs the marketdata parsers on the
content string (no file is ever written or read -- section 5) and answers
with a row count, or a typed error carrying the source name and row
coordinates.  Equality is against the same parse_*_text entry points.
"""
import json
from datetime import date

from yubi_bond.marketdata import (
    parse_bonds_text,
    parse_curve_text,
    parse_quotes_text,
)

BONDS_CSV = (
    "bond_id,type,face,coupon_rate,rate_unit,frequency,day_count,"
    "issue_date,maturity_date,calendar,business_day_convention,eom,amortization\n"
    "I-1,fixed_rate,1000,5,percent,2,30/360,2024-01-15,2027-01-15,US,Following,false,bullet\n"
    "I-2,fixed_rate,100,4.5,percent,4,30/360,2023-06-01,2028-06-01,US,Following,false,bullet\n"
)
QUOTES_CSV = "bond_id,quote_date,price,yield,yield_unit\nI-1,2026-12-01,99.5,,\n"
CURVE_CSV = (
    "tenor_years,zero_rate,rate_unit\n"
    "1,0.03,decimal\n5,0.035,decimal\n10,0.04,decimal\n"
)


def test_ingest_bonds_rows(client):
    r = client.post("/api/ingest/validate", json={
        "kind": "bonds", "format": "csv", "content": BONDS_CSV})
    assert r.status_code == 200
    body = r.json()
    assert body["rows"] == len(parse_bonds_text(BONDS_CSV, "csv", "bonds.csv"))
    assert body["rows"] == 2
    assert body["kind"] == "bonds" and body["format"] == "csv"


def test_ingest_quotes_rows_and_as_of(client):
    r = client.post("/api/ingest/validate", json={
        "kind": "quotes", "format": "csv", "content": QUOTES_CSV,
        "as_of": "2026-12-03", "max_age_days": 5})
    assert r.status_code == 200
    assert r.json()["rows"] == len(
        parse_quotes_text(QUOTES_CSV, "csv", "quotes.csv", date(2026, 12, 3), 5))


def test_ingest_quotes_missing_as_of_422(client):
    r = client.post("/api/ingest/validate", json={
        "kind": "quotes", "format": "csv", "content": QUOTES_CSV})
    assert r.status_code == 422
    assert r.json()["error"]["type"] == "CLIInputError"


def test_ingest_quote_after_as_of_422(client):
    r = client.post("/api/ingest/validate", json={
        "kind": "quotes", "format": "csv", "content": QUOTES_CSV,
        "as_of": "2026-11-01"})  # quote (2026-12-01) is dated after as_of
    assert r.status_code == 422
    assert r.json()["error"]["type"] == "SchemaError"


def test_ingest_stale_quote_422(client):
    r = client.post("/api/ingest/validate", json={
        "kind": "quotes", "format": "csv", "content": QUOTES_CSV,
        "as_of": "2026-12-20", "max_age_days": 5})  # age 19 > 5
    assert r.status_code == 422
    assert r.json()["error"]["type"] == "StaleDataError"


def test_ingest_curve_rows(client):
    r = client.post("/api/ingest/validate", json={
        "kind": "curve", "format": "csv", "content": CURVE_CSV})
    assert r.status_code == 200
    body = r.json()
    assert body["rows"] == len(parse_curve_text(CURVE_CSV, "csv", "curve.csv"))
    assert body["rows"] == 3


def test_ingest_curve_too_few_nodes_422(client):
    one_node = "tenor_years,zero_rate,rate_unit\n1,0.03,decimal\n"
    r = client.post("/api/ingest/validate", json={
        "kind": "curve", "format": "csv", "content": one_node})
    assert r.status_code == 422
    assert r.json()["error"]["type"] == "SchemaError"


def test_ingest_unknown_kind_422(client):
    r = client.post("/api/ingest/validate", json={
        "kind": "swaps", "format": "csv", "content": BONDS_CSV})
    assert r.status_code == 422
    assert r.json()["error"]["type"] == "CLIInputError"


def test_ingest_bad_format_422(client):
    r = client.post("/api/ingest/validate", json={
        "kind": "bonds", "format": "xml", "content": BONDS_CSV})
    assert r.status_code == 422
    assert r.json()["error"]["type"] == "SchemaError"


def test_ingest_bad_row_reports_coordinates(client):
    broken = (
        "bond_id,type,face,coupon_rate,rate_unit,frequency,day_count,"
        "issue_date,maturity_date,calendar,business_day_convention,eom,amortization\n"
        ",fixed_rate,1000,5,percent,2,30/360,2024-01-15,2027-01-15,US,Following,false,bullet\n"
    )
    r = client.post("/api/ingest/validate", json={
        "kind": "bonds", "format": "csv", "content": broken})
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["type"] == "SchemaError"
    assert "bonds.csv" in err["message"]  # source coordinates present


def test_ingest_duplicate_bond_422(client):
    dup = BONDS_CSV + (
        "I-1,fixed_rate,500,3,percent,2,30/360,2025-01-15,2028-01-15,"
        "US,Following,false,bullet\n"
    )
    r = client.post("/api/ingest/validate", json={
        "kind": "bonds", "format": "csv", "content": dup})
    assert r.status_code == 422
    assert r.json()["error"]["type"] == "DuplicateKeyError"


def test_ingest_content_not_text_422(client):
    r = client.post("/api/ingest/validate", json={
        "kind": "bonds", "format": "csv", "content": 123})
    assert r.status_code == 422
    assert r.json()["error"]["type"] == "CLIInputError"


def test_ingest_json_format(client):
    rows = [{
        "bond_id": "J-1", "type": "fixed_rate", "face": 100.0,
        "coupon_rate": 5.0, "rate_unit": "percent", "frequency": 2,
        "day_count": "30/360", "issue_date": "2024-01-15",
        "maturity_date": "2027-01-15", "calendar": "US",
        "business_day_convention": "Following", "eom": False,
        "amortization": "bullet",
    }]
    content = json.dumps(rows)
    r = client.post("/api/ingest/validate", json={
        "kind": "bonds", "format": "json", "content": content})
    assert r.status_code == 200
    assert r.json()["rows"] == len(parse_bonds_text(content, "json", "bonds.json"))