"""Explainable CAN SLIM-inspired fundamental score; not a substitute for filings review."""
from __future__ import annotations
from typing import Mapping, Any

FIELDS = ("quarterly_eps_growth_yoy_pct", "annual_eps_growth_3y_pct", "sales_growth_yoy_pct",
          "return_on_equity_pct", "institutional_ownership_change_pct", "shares_outstanding_change_pct")


def evaluate_can_slim(data: Mapping[str, Any]) -> dict[str, Any]:
    rules = {
        "C_quarterly_eps": ("quarterly_eps_growth_yoy_pct", 25, "gte"),
        "A_annual_eps": ("annual_eps_growth_3y_pct", 25, "gte"),
        "N_sales_growth": ("sales_growth_yoy_pct", 20, "gte"),
        "L_leadership_rs": ("rs_percentile", 80, "gte"),
        "I_institutional_accumulation": ("institutional_ownership_change_pct", 0, "gt"),
        "S_supply_not_expanding": ("shares_outstanding_change_pct", 10, "lte"),
        "profitability_roe": ("return_on_equity_pct", 17, "gte"),
    }
    conditions, passed, known = [], 0, 0
    for name, (field, threshold, op) in rules.items():
        value = data.get(field)
        ok = None if value is None else ({"gte": value >= threshold, "gt": value > threshold, "lte": value <= threshold}[op])
        if ok is not None:
            known += 1
            passed += int(ok)
        conditions.append({"condition": name, "field": field, "value": value,
                           "operator": op, "threshold": threshold, "passed": ok})
    status = "NOT_EVALUABLE" if known < 5 else ("PASS" if passed >= 5 and all(c["passed"] is not False for c in conditions[:4]) else "FAIL")
    return {"status": status, "score": round(passed/known*100,2) if known else None,
            "coverage": f"{known}/{len(rules)}", "conditions": conditions,
            "summary": f"{status}: {passed}/{known} available CAN SLIM-inspired checks passed"}
