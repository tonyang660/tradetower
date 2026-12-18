from decision_rollup import get_funnel

def get_decision_funnel(account_id: int):
    funnel, metadata = get_funnel(account_id)
    return {"ok": True, "account_id": account_id,
            "funnel": funnel, "read_model": metadata}
