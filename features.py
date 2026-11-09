import os
import numpy as np
import pandas as pd
from scipy.optimize import minimize

from calculations import weighted_defensive_rating, weighted_average_points

# "csv" -> 5 θέσεις (PG/SG/SF/PF/C) από data/player_positions_by_id.csv
# "api" -> 3 θέσεις (G/F/C) απευθείας από το API, χωρίς CSV
POSITION_MODE = "csv"

POSITIONS_FILE = "data/player_positions_by_id.csv"
MANUAL_FILE = "data/positions_manual.csv"      # εδώ συμπληρώνεις χειροκίνητα τις θέσεις που λείπουν
API_GROUP_TO_POS = {"Guard": "G", "Forward": "F", "Center": "C"}
POSITION_ORDER = ["PG", "SG", "SF", "PF", "C"] if POSITION_MODE == "csv" else ["G", "F", "C"]

# (X, B, C): expected = avg * (X + B*matchup_edge + C*(form-1))
# Ξεκινάμε από τις τιμές που είχες (X=0.93, Y=1.2) και C=0 μέχρι να υπάρξουν δεδομένα
DEFAULT_PARAMS = (0.93, 1.2, 0.0)


def _read_positions_file(path):
    """Διαβάζει CSV που έχει σωθεί από Excel (;), με BOM, ή με ελληνική κωδικοποίηση."""
    last_cols = None
    for enc in ("utf-8-sig", "cp1253", "iso-8859-1"):
        for sep in (",", ";", "\t"):
            try:
                df = pd.read_csv(path, sep=sep, encoding=enc)
            except (UnicodeDecodeError, pd.errors.ParserError):
                continue
            df.columns = df.columns.astype(str).str.strip().str.lower()
            last_cols = list(df.columns)
            if {"player_id", "position"} <= set(df.columns):
                return df
    raise ValueError(
        f"Το {path} πρέπει να έχει στήλες 'player_id' και 'position'.\n"
        f"Βρέθηκαν οι στήλες: {last_cols}\n"
        "Αν η πρώτη γραμμή του αρχείου δεν είναι η επικεφαλίδα "
        "(player_id,api_name,team,group,position,csv_name), πρόσθεσέ την."
    )


def _clean_positions(pos, warn_label=None):
    pos = pos.copy()
    pos["player_id"] = pd.to_numeric(pos["player_id"], errors="coerce")
    pos["position"] = pos["position"].astype("string").str.strip().str.upper()
    bad = pos[~pos["position"].isin(POSITION_ORDER) | pos["player_id"].isna()]
    if warn_label and len(bad):
        print(f"⚠️  {len(bad)} γραμμές στο {warn_label} αγνοούνται (κενή/άκυρη θέση ή id). "
              f"Επιτρεπτές θέσεις: {POSITION_ORDER}")
    pos = pos.drop(bad.index)
    pos["player_id"] = pos["player_id"].astype("int64")
    return pos[["player_id", "position"]]


def load_positions():
    if POSITION_MODE == "api":
        return None
    if not os.path.exists(POSITIONS_FILE):
        raise FileNotFoundError(f"Λείπει το {POSITIONS_FILE}. Τρέξε πρώτα: python build_positions_map.py")

    pos = _clean_positions(_read_positions_file(POSITIONS_FILE), warn_label=POSITIONS_FILE)

    # Χειροκίνητες θέσεις: υπερισχύουν του κύριου αρχείου. Κενές γραμμές = "δεν έχει συμπληρωθεί ακόμα".
    if os.path.exists(MANUAL_FILE):
        man = _read_positions_file(MANUAL_FILE).dropna(subset=["position"])
        man = _clean_positions(man, warn_label=MANUAL_FILE)
        pos = pd.concat([pos, man], ignore_index=True)

    return pos.drop_duplicates("player_id", keep="last")


def export_missing_positions(df):
    """
    Βρίσκει παίκτες χωρίς θέση και τους ΠΡΟΣΘΕΤΕΙ (με κενή θέση) στο MANUAL_FILE,
    χωρίς να πειράζει όσα έχεις ήδη συμπληρώσει. Επιστρέφει τον πίνακα των ελλειπόντων.
    """
    miss = (df[df["position"].isna()].sort_values("week").groupby("player_id")
            .agg(player_name=("player_name", "last"), team=("team_name", "last"),
                 group=("position_group", "last"), games=("pdk", "count"),
                 avg_points=("pdk", "mean"), cr=("cr", "last"))
            .reset_index().sort_values("avg_points", ascending=False))
    if miss.empty:
        return miss

    if os.path.exists(MANUAL_FILE):
        existing = _read_positions_file(MANUAL_FILE)
        new = miss[~miss["player_id"].isin(pd.to_numeric(existing["player_id"], errors="coerce"))]
        out = pd.concat([existing, new.assign(position="")], ignore_index=True)
    else:
        out = miss.assign(position="")

    os.makedirs("data", exist_ok=True)
    out.to_csv(MANUAL_FILE, index=False)
    return miss


def attach_positions(df, positions):
    df = df.copy()
    if POSITION_MODE == "api":
        df["position"] = df["position_group"].map(API_GROUP_TO_POS)
    else:
        df = df.drop(columns=["position"], errors="ignore").merge(positions, on="player_id", how="left")
    return df


def build_projection(all_data, next_opponents, decay1, decay2):
    """all_data: μόνο εβδομάδες ΠΡΙΝ την εβδομάδα πρόβλεψης, με στήλη position."""
    all_data = all_data.dropna(subset=["position"])

    wdef = weighted_defensive_rating(all_data, decay_factor=decay1)
    proj = weighted_average_points(all_data, decay_factor=decay2)

    last_week = all_data["week"].max()
    recent = (all_data[all_data["week"] >= last_week - 2]
              .groupby("player_id")["pdk"].mean().rename("recent_avg"))
    proj = proj.merge(recent, on="player_id", how="left")
    proj["form"] = ((proj["recent_avg"] / proj["average_points"])
                    .where(proj["average_points"] > 1).clip(0.6, 1.5).fillna(1.0))

    proj["next_opponent"] = proj["team_name"].map(next_opponents)
    proj = proj.merge(
        wdef.rename(columns={"opponent_team_name": "next_opponent"}),
        on=["next_opponent", "position"], how="left")

    league_avg = wdef.groupby("position")["defensive_rating"].mean()
    proj["league_avg"] = proj["position"].map(league_avg)
    proj["matchup_edge"] = ((proj["defensive_rating"] - proj["league_avg"]) /
                            proj["league_avg"]).fillna(0).clip(-0.35, 0.35)
    return proj.drop(columns=["league_avg", "recent_avg"]), wdef


def predict(df, params=DEFAULT_PARAMS):
    X, B, C = params
    return df["average_points"] * (X + B * df["matchup_edge"] + C * (df["form"] - 1))


def fit_params(hist, init=DEFAULT_PARAMS, min_rows=300):
    h = hist.dropna(subset=["average_points", "matchup_edge", "form", "actual_points"])
    if len(h) < min_rows:
        return init, False

    def loss(p):
        return np.mean((predict(h, p) - h["actual_points"]) ** 2)

    res = minimize(loss, x0=list(init), method="Nelder-Mead")
    X, B, C = res.x
    if not (0.5 <= X <= 1.6 and -1 <= B <= 3 and -1 <= C <= 2):
        return init, False
    return tuple(float(v) for v in res.x), True
