import gzip
from pathlib import Path

import pytest

from app.data.security_master import parse_security_master


def test_parse_nse_mii_udiff_headers_and_non_equity_rejection(tmp_path: Path):
    source = tmp_path / "NSE_CM_security_17112026.csv"
    source.write_text(
        "FinInstrmId,ISIN,TckrSymb,SctySrs,FinInstrmTp,FinInstrmNm\n"
        "10666,INE160A01022,PNB,EQ,STK,PUNJAB NATIONAL BANK\n"
        "99999,,LIQUIDETF,EQ,MF,LIQUID ETF\n",
        encoding="utf-8",
    )
    fmt, digest, rows, rejected = parse_security_master(source)
    assert fmt == "NSE_MII_CM"
    assert len(digest) == 64
    assert len(rows) == 1
    assert rows[0].symbol == "PNB"
    assert rows[0].series == "EQ"
    assert rows[0].isin == "INE160A01022"
    assert rows[0].instrument_id == "10666"
    assert len(rejected) == 1
    assert "Non-equity" in rejected[0]["reason"]


def test_parse_tradable_equity_csv_headers(tmp_path: Path):
    source = tmp_path / "equity.csv"
    source.write_text(
        "SYMBOL,NAME OF COMPANY,SERIES,ISIN NUMBER\n"
        "RELIANCE,Reliance Industries Limited,EQ,INE002A01018\n",
        encoding="utf-8",
    )
    fmt, _, rows, rejected = parse_security_master(source)
    assert fmt == "NSE_TRADABLE_EQUITY_CSV"
    assert rows[0].symbol == "RELIANCE"
    assert rows[0].security_name == "Reliance Industries Limited"
    assert rejected == []


def test_parse_gzip_input(tmp_path: Path):
    source = tmp_path / "equity.csv.gz"
    payload = (
        "SYMBOL,NAME OF COMPANY,SERIES,ISIN NUMBER\n"
        "INFY,Infosys Limited,EQ,INE009A01021\n"
    ).encode()
    with gzip.open(source, "wb") as handle:
        handle.write(payload)
    _, _, rows, _ = parse_security_master(source)
    assert rows[0].symbol == "INFY"


def test_reject_missing_required_headers(tmp_path: Path):
    source = tmp_path / "bad.csv"
    source.write_text("SYMBOL,NAME\nABC,ABC Limited\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Unsupported NSE security-master headers"):
        parse_security_master(source)



def test_parse_nse_mii_security_type_and_delete_flags(tmp_path: Path):
    source = tmp_path / "NSE_CM_security_flags.csv"
    source.write_text(
        "FinInstrmId,ISIN,TckrSymb,SctySrs,FinInstrmNm,SctyTpFlg,DelFlg,ListgDt\n"
        "1,INE160A01022,PNB,EQ,PUNJAB NATIONAL BANK,0,N,907718400\n"
        "2,INF000000001,LIQUIDETF,EQ,LIQUID ETF,4,N,0\n"
        "3,INE999A01011,OLDSTOCK,EQ,OLD STOCK,0,Y,0\n",
        encoding="utf-8",
    )
    _, _, rows, rejected = parse_security_master(source)
    assert [row.symbol for row in rows] == ["PNB"]
    assert rows[0].listing_date.isoformat() == "1998-10-07"
    assert len(rejected) == 2
    assert any("security type flag" in row["reason"] for row in rejected)
    assert any("Deleted instrument" in row["reason"] for row in rejected)


def test_parse_nse_mii_epoch_listing_dates(tmp_path: Path):
    source = tmp_path / "NSE_CM_security_dates.csv"
    source.write_text(
        "FinInstrmId,ISIN,TckrSymb,SctySrs,FinInstrmNm,SctyTpFlg,DelFlg,ListgDt\n"
        "1,INE160A01022,PNB,EQ,PUNJAB NATIONAL BANK,0,N,1029369600\n"
        "2,INE999A01011,ABC,EQ,ABC LIMITED,0,N,0\n",
        encoding="utf-8",
    )
    _, _, rows, _ = parse_security_master(source)
    assert rows[0].listing_date.isoformat() == "2002-08-15"
    assert rows[1].listing_date is None
