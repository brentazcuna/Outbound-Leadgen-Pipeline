"""Google Sheets client. Service-account auth, existing pipeline discipline:
34-row write batches, header verification before positional writes, read-back
after writes. All ranges are against normalized tabs (queue header = row 1)."""
from __future__ import annotations

import json
import os
from functools import lru_cache

from google.oauth2 import service_account
from googleapiclient.discovery import build

from .core import SPREADSHEET_ID

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
WRITE_BATCH_ROWS = 34  # existing pipeline limit, kept


@lru_cache(maxsize=1)
def _service():
    raw = os.environ["GOOGLE_SERVICE_ACCOUNT_JSON"]
    info = json.loads(raw)
    creds = service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
    return build("sheets", "v4", credentials=creds, cache_discovery=False)


def get_values(range_a1: str) -> list[list]:
    resp = (
        _service().spreadsheets().values()
        .get(spreadsheetId=SPREADSHEET_ID, range=range_a1)
        .execute()
    )
    return resp.get("values", [])


def update_values(range_a1: str, values: list[list], raw: bool = True) -> None:
    _service().spreadsheets().values().update(
        spreadsheetId=SPREADSHEET_ID,
        range=range_a1,
        valueInputOption="RAW" if raw else "USER_ENTERED",
        body={"values": values},
    ).execute()


def append_rows(tab: str, rows: list[list], expected_width: int) -> int:
    """Append in batches of 34, INSERT_ROWS + USER_ENTERED (existing contract).
    Every row is validated to exactly expected_width before any call: column
    count errors cause silent row-level data shifts, so this is a hard check."""
    for i, row in enumerate(rows):
        if len(row) != expected_width:
            raise ValueError(
                f"Row {i} has {len(row)} columns, expected {expected_width}. "
                "Refusing to write: width mismatch shifts data silently."
            )
    written = 0
    for start in range(0, len(rows), WRITE_BATCH_ROWS):
        batch = rows[start : start + WRITE_BATCH_ROWS]
        _service().spreadsheets().values().append(
            spreadsheetId=SPREADSHEET_ID,
            range=f"'{tab}'!A:A",
            valueInputOption="USER_ENTERED",
            insertDataOption="INSERT_ROWS",
            body={"values": batch},
        ).execute()
        written += len(batch)
    return written


def verify_header(tab: str, expected: list[str]) -> None:
    """Abort-before-write discipline: the header must match the schema exactly."""
    actual = get_values(f"'{tab}'!1:1")
    actual_row = actual[0] if actual else []
    if [c.strip() for c in actual_row[: len(expected)]] != expected:
        raise RuntimeError(
            f"Header mismatch on '{tab}'.\nExpected: {expected}\nFound:    {actual_row}\n"
            "Aborting: never write blindly by position."
        )


def row_count(tab: str) -> int:
    return len(get_values(f"'{tab}'!A:A"))
