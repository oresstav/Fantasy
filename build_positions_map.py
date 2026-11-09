"""
Τρέχεις ΜΙΑ φορά (και ξανά όταν έρθουν νέοι παίκτες).
Συνδέει το παλιό data/player_positions.csv (πλήρη ονόματα) με τα player_id του νέου API
(συντομευμένα ονόματα, π.χ. "K. Akobundu-Ehiogu") και γράφει data/player_positions_by_id.csv.
"""
import re
import difflib
import unicodedata
from collections import defaultdict

import pandas as pd

from data_fetching import get_latest_week, get_matchday_data, get_team_names

CSV_IN = "data/player_positions.csv"
CSV_OUT = "data/player_positions_by_id.csv"
UNMATCHED_OUT = "data/positions_unmatched.csv"
GROUP_OF = {"PG": "Guard", "SG": "Guard", "SF": "Forward", "PF": "Forward", "C": "Center"}


def norm(s):
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s.lower().replace(".", " ")).strip()


def keys_full(name):
    t = norm(name).split()
    if len(t) < 2:
        return []
    return [f"{t[0][0]} {' '.join(t[1:])}", f"{t[0][0]} {t[-1]}"]


def keys_api(name):
    t = norm(name).split()
    if len(t) < 2:
        return [norm(name)]
    return [" ".join(t), f"{t[0]} {t[-1]}"]


def main():
    latest = get_latest_week()
    if latest is None:
        raise SystemExit("Δεν βρέθηκαν δεδομένα από το API.")

    # Όλοι οι παίκτες που έχουν παίξει φέτος (η πιο πρόσφατη ομάδα τους)
    players = (pd.concat([get_matchday_data(w) for w in range(1, latest + 1)], ignore_index=True)
               .sort_values("week").drop_duplicates("player_id", keep="last"))

    abbr_to_name = {}
    for w in range(1, latest + 1):
        abbr_to_name.update(get_team_names(w))
    name_to_abbr = {v: k for k, v in abbr_to_name.items()}

    csv = pd.read_csv(CSV_IN, encoding="ISO-8859-1")
    csv = csv.replace("\xa0", " ", regex=True)
    csv.columns = csv.columns.str.strip()
    csv["position"] = csv["position"].astype(str).str.strip().str.upper()
    csv["team_name"] = csv["team_name"].astype(str).str.strip().str.lower()

    index = defaultdict(list)
    for i, name in csv["player_name"].items():
        for k in set(keys_full(name)):
            index[k].append(i)

    def csv_team_abbr(team):
        m = difflib.get_close_matches(team, list(name_to_abbr), n=1, cutoff=0.5)
        return name_to_abbr[m[0]] if m else None

    rows, unmatched = [], []
    for _, p in players.iterrows():
        cands = []
        for k in keys_api(p["player_name"]):
            cands = index.get(k, [])
            if cands:
                break

        if len(cands) > 1:   # 1) συμβατή ομάδα θέσης (Guard/Forward/Center)
            cands = [i for i in cands if GROUP_OF.get(csv.at[i, "position"]) == p["position_group"]] or cands
        if len(cands) > 1:   # 2) ίδια ομάδα
            cands = [i for i in cands if csv_team_abbr(csv.at[i, "team_name"]) == p["team_name"]] or cands

        rec = {"player_id": p["player_id"], "api_name": p["player_name"],
               "team": p["team_name"], "group": p["position_group"]}
        if len(cands) == 1:
            rows.append({**rec, "position": csv.at[cands[0], "position"],
                         "csv_name": csv.at[cands[0], "player_name"]})
        else:
            unmatched.append({**rec, "position": "", "csv_name": "", "n_candidates": len(cands)})

    out = pd.DataFrame(rows)
    out.to_csv(CSV_OUT, index=False)
    pd.DataFrame(unmatched).to_csv(UNMATCHED_OUT, index=False)

    print(f"✅ Αντιστοιχίστηκαν {len(out)} / {len(players)} παίκτες -> {CSV_OUT}")
    print(f"⚠️  {len(unmatched)} χωρίς θέση -> συμπλήρωσε τη στήλη 'position' στο {UNMATCHED_OUT} "
          f"(PG/SG/SF/PF/C) και βάλε τις γραμμές στο {CSV_OUT}")


if __name__ == "__main__":
    main()
