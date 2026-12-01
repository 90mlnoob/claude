from __future__ import annotations

import gzip
from pathlib import Path

import pytest

from app.data.reference_data import parse_reference_csv


def write_csv(tmp_path: Path, name: str, content: str) -> Path:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


def test_parse_corporate_actions_and_reject_invalid_ratio(tmp_path: Path):
    path = write_csv(tmp_path, "actions.csv", """SYMBOL,SERIES,ISIN,PURPOSE,EX_DATE,RECORD_DATE,NUMERATOR,DENOMINATOR,AMOUNT
ABC,EQ,INE123A01011,Bonus,2026-05-10,2026-05-11,1,2,
XYZ,EQ,INE123A01022,Split,2026-06-10,2026-06-11,10,0,
""")
    digest, accepted, rejected = parse_reference_csv(path, "corporate-actions")
    assert len(digest) == 64
    assert len(accepted) == 1
    assert accepted[0]["action_type"] == "Bonus"
    assert accepted[0]["ratio_numerator"] == 1
    assert accepted[0]["ex_date"].isoformat() == "2026-05-10"
    assert len(rejected) == 1
    assert "ratio must be positive" in rejected[0]["reason"]


def test_parse_surveillance_weekly_monday(tmp_path: Path):
    path = write_csv(tmp_path, "gsm.csv", """SYMBOL,SERIES,ISIN,FRAMEWORK,STAGE,EFFECTIVE_FROM,EFFECTIVE_TO,TRADING_FREQUENCY,ALLOWED_WEEKDAY,REASON
MASKINVEST,EQ,INE123A01011,GSM,III,01-Feb-2024,,ONCE_A_WEEK,MONDAY,Weekly trading
""")
    _, accepted, rejected = parse_reference_csv(path, "surveillance")
    assert not rejected
    assert accepted[0]["allowed_weekday_iso"] == 1
    assert accepted[0]["effective_from"].isoformat() == "2024-02-01"
    assert accepted[0]["effective_to"] is None


def test_symbol_change_requires_isin_and_effective_date(tmp_path: Path):
    path = write_csv(tmp_path, "symbols.csv", """OLD_SYMBOL,NEW_SYMBOL,ISIN,SERIES,EFFECTIVE_DATE
SPYL,SHEKHAWATI,INE123A01011,EQ,2024-08-09
OLDCO,NEWCO,,EQ,2025-01-01
""")
    _, accepted, rejected = parse_reference_csv(path, "symbol-changes")
    assert len(accepted) == 1
    assert accepted[0]["old_symbol"] == "SPYL"
    assert accepted[0]["new_symbol"] == "SHEKHAWATI"
    assert len(rejected) == 1
    assert "needs ISIN" in rejected[0]["reason"]


def test_calendar_accepts_open_closed_and_rejects_unknown(tmp_path: Path):
    path = write_csv(tmp_path, "calendar.csv", """SESSION_DATE,SESSION_STATUS,SESSION_TYPE,MARKET_OPEN,MARKET_CLOSE
2026-01-26,CLOSED,REGULAR,,
2026-11-08,SPECIAL,MUHURAT,18:00,19:00
2026-01-01,NO_TRADING,REGULAR,,
""")
    _, accepted, rejected = parse_reference_csv(path, "calendar")
    assert len(accepted) == 2
    assert accepted[1]["session_status"] == "SPECIAL"
    assert len(rejected) == 1


def test_reads_gzip_csv(tmp_path: Path):
    path = tmp_path / "calendar.csv.gz"
    payload = b"SESSION_DATE,SESSION_STATUS\n2026-01-26,CLOSED\n"
    path.write_bytes(gzip.compress(payload))
    _, accepted, rejected = parse_reference_csv(path, "calendar")
    assert len(accepted) == 1
    assert not rejected


def test_unknown_kind_is_rejected(tmp_path: Path):
    path = write_csv(tmp_path, "x.csv", "a\n1\n")
    with pytest.raises(ValueError, match="Unsupported"):
        parse_reference_csv(path, "other")
