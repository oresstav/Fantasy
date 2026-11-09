import numpy as np
import pandas as pd


def _prepare(df, decay_factor):
    df = df.copy().dropna(subset=["pdk"])      # DNP -> NaN: δεν πρέπει να μπαίνουν στα βάρη

    latest_week = df["week"].max()
    df["weeks_ago"] = latest_week - df["week"]
    df["recency_weight"] = np.exp(-decay_factor * df["weeks_ago"])

    # Βάρος "ρόλου": λεπτά αν υπάρχουν, αλλιώς το cr (τιμή παίκτη) ως proxy
    if "min" in df.columns and df["min"].notna().any():
        df["role_weight"] = (df["min"] / 40).fillna(0)
    else:
        cr = df["cr"].astype(float)
        df["role_weight"] = (cr / cr.mean()).fillna(1.0).clip(lower=0.05)
    return df


def weighted_defensive_rating(df, decay_factor=0.1):
    """Σταθμισμένος μέσος pdk που δέχεται κάθε αντίπαλος ανά θέση."""
    df = _prepare(df, decay_factor).dropna(subset=["opponent_team_name", "position"])

    df["w"] = df["role_weight"] * df["recency_weight"]
    df["wp"] = df["pdk"] * df["w"]

    g = df.groupby(["opponent_team_name", "position"])[["wp", "w"]].sum()
    result = (g["wp"] / g["w"]).rename("defensive_rating").reset_index()
    return result


def weighted_average_points(df, decay_factor=0.1):
    """Σταθμισμένος μέσος pdk ανά παίκτη (με βάση player_id)."""
    df = _prepare(df, decay_factor).sort_values("week")
    df["wp"] = df["pdk"] * df["recency_weight"]

    agg = {"player_name": "last", "team_name": "last", "cr": "last",
           "wp": "sum", "recency_weight": "sum"}
    if "position" in df.columns:
        agg["position"] = "last"

    out = df.groupby("player_id").agg(agg).reset_index()
    out["average_points"] = out["wp"] / out["recency_weight"]
    return out.drop(columns=["wp", "recency_weight"])
