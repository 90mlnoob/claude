"""Coverage-aware composite research score with explicit hard-gate reasons."""
from __future__ import annotations
from typing import Mapping, Any

DEFAULT_WEIGHTS={"market_condition":10,"sector_strength":10,"minervini_trend_template":15,
 "relative_strength":20,"can_slim_fundamentals":15,"price_volume":10,"vcp_base_quality":15,"risk_reward":5}


def score_candidate(*, components: Mapping[str,float|None], weights: Mapping[str,float]|None=None,
                    avg_turnover_inr: float|None=None, min_turnover_inr: float=20_000_000,
                    risk_reward: float|None=None, require_liquidity: bool=True) -> dict[str,Any]:
    w=dict(DEFAULT_WEIGHTS); w.update(weights or {})
    available={k:(float(v),float(w.get(k,0))) for k,v in components.items() if v is not None and w.get(k,0)>0}
    denom=sum(weight for _,weight in available.values())
    score=sum(value*weight for value,weight in available.values())/denom if denom else None
    reasons=[]
    if avg_turnover_inr is None:
        if require_liquidity: reasons.append("LIQUIDITY_NOT_EVALUABLE")
    elif avg_turnover_inr < min_turnover_inr: reasons.append("BELOW_MINIMUM_LIQUIDITY")
    if risk_reward is not None and risk_reward<=0: reasons.append("NON_POSITIVE_REWARD_RISK")
    if not available: reasons.append("NO_SCORABLE_COMPONENTS")
    coverage=round(denom/sum(w.values())*100,1) if sum(w.values()) else 0
    status="REJECTED" if any(x in reasons for x in ("BELOW_MINIMUM_LIQUIDITY","NON_POSITIVE_REWARD_RISK")) else (
        "NOT_EVALUABLE" if score is None or (require_liquidity and avg_turnover_inr is None) else "ELIGIBLE_FOR_REVIEW")
    return {"score":round(score,2) if score is not None else None,"coverage_pct":coverage,
            "status":status,"components":dict(components),"component_weights":w,"weights_used":{k:v[1] for k,v in available.items()},
            "avg_turnover_proxy_inr":round(avg_turnover_inr,2) if avg_turnover_inr is not None else None,
            "risk_reward":risk_reward,"reason_codes":reasons,
            "score_band":("HIGHEST_PRIORITY" if score is not None and score>=85 else "STRONG" if score is not None and score>=75 else "WATCHLIST" if score is not None and score>=65 else "LOWER_PRIORITY")}
