import os
import pandas as pd

from data_fetching import get_next_week_opponents
from features import build_projection

HISTORY_CSV = "data/historical_projections.csv"


def load_history():
    if os.path.exists(HISTORY_CSV):
        return pd.read_csv(HISTORY_CSV, sep=";")
    return pd.DataFrame()


def update_history(all_data, latest_week, n_weeks, decay1, decay2):
    """
    Για κάθε εβδομάδα W: πρόβλεψη με δεδομένα [W-n, W-1] + αντίπαλοι της W,
    και actual_points = πραγματικά pdk της W. Έτσι δεν υπάρχει leakage.
    Η τελευταία εβδομάδα ξαναϋπολογίζεται πάντα (μπορεί να ήταν μισή την προηγούμενη φορά).
    ΣΗΜΑΝΤΙΚΟ: αν αλλάξεις decay factors / N_WEEKS_AGO, σβήσε το historical CSV.
    """
    hist = load_history()
    if not hist.empty:
        hist = hist[hist["week"] < latest_week]
    done = set(hist["week"].unique()) if not hist.empty else set()

    new_rows = []
    for w in range(2, latest_week + 1):
        if w in done:
            continue
        train = all_data[(all_data["week"] < w) & (all_data["week"] >= w - n_weeks)]
        if train.empty:
            continue
        opps = get_next_week_opponents(w)
        if not opps:
            continue

        proj, _ = build_projection(train, opps, decay1, decay2)
        actual = (all_data[all_data["week"] == w][["player_id", "pdk"]]
                  .rename(columns={"pdk": "actual_points"}))
        rows = proj.merge(actual, on="player_id", how="inner")
        rows["week"] = w
        new_rows.append(rows[["week", "player_id", "player_name", "team_name", "position",
                              "average_points", "matchup_edge", "form", "actual_points"]])
        print(f"History: week {w} -> {len(rows)} rows")

    if new_rows:
        hist = pd.concat([hist] + new_rows, ignore_index=True)
    if not hist.empty:
        os.makedirs("data", exist_ok=True)
        hist.sort_values(["week", "player_name"]).to_csv(HISTORY_CSV, index=False, sep=";")
    return hist
