import os
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import seaborn as sns

from data_fetching import (get_latest_week, get_matchday_data, get_next_week_opponents,
                           get_current_prices, get_price_history, dropped_position_labels)
from features import (POSITION_ORDER, MANUAL_FILE, load_positions, attach_positions,
                      export_missing_positions, apply_current_prices,
                      build_projection, predict, fit_params, DEFAULT_PARAMS)
from history import update_history

# =====================================
# 🔧 SETTINGS
# =====================================

DECAY_FACTOR_1 = 0.05      # defensive rating
DECAY_FACTOR_2 = 0.07      # average points
N_WEEKS_AGO = 19           # μέγεθος παραθύρου (σε εβδομάδες)
LATEST_WEEK_OVERRIDE = None

os.makedirs("data", exist_ok=True)
sns.set_style("whitegrid")

# =====================================
# 1️⃣ Δεδομένα
# =====================================

# latest_week = LATEST_WEEK_OVERRIDE or get_latest_week()
latest_week = 11

if latest_week is None:
    raise Exception("Δεν βρέθηκε διαθέσιμη αγωνιστική.")
next_week = latest_week + 1
print(f"Latest week: {latest_week} | Next week: {next_week}")

frames = [get_matchday_data(w) for w in range(1, latest_week + 1)]
all_data = pd.concat([f for f in frames if not f.empty], ignore_index=True)
if dropped_position_labels:
    print(f"ℹ️  Αγνοήθηκαν γραμμές που δεν είναι παίκτες (θέση: {sorted(dropped_position_labels)}).")

print("\nΈλεγχος δεδομένων ανά εβδομάδα (αν κάποια εβδομάδα έχει μέσο ~0, κάτι πάει στραβά):")
print(all_data.groupby("week")["pdk"].agg(players="count", mean_pdk="mean").round(1).T.to_string())

positions = load_positions()
all_data = attach_positions(all_data, positions)
miss = export_missing_positions(all_data)
if not miss.empty:
    print(f"\n⚠️  {len(miss)} παίκτες χωρίς θέση (ΕΞΑΙΡΟΥΝΤΑΙ από το μοντέλο). Οι πιο σημαντικοί:")
    print(miss.head(10)[["player_name", "team", "group", "games", "avg_points", "cr"]].round(1).to_string(index=False))
    print(f"-> Συμπλήρωσε τη στήλη 'position' ({'/'.join(POSITION_ORDER)}) στο {MANUAL_FILE} και ξανατρέξε.\n")
all_data = all_data.dropna(subset=["position"])

next_opps = get_next_week_opponents(next_week)
if not next_opps:
    raise Exception(f"Δεν βρέθηκε πρόγραμμα για την εβδομάδα {next_week}.")

# =====================================
# 2️⃣ History (χωρίς leakage) + βελτιστοποίηση παραμέτρων
# =====================================

hist = update_history(all_data, latest_week, N_WEEKS_AGO, DECAY_FACTOR_1, DECAY_FACTOR_2)
params, fitted = fit_params(hist) if not hist.empty else (DEFAULT_PARAMS, False)
print(f"Params (X, B, C) = {tuple(round(p, 3) for p in params)} "
      f"({'fitted από history' if fitted else 'default - λίγα δεδομένα'})")

# =====================================
# 3️⃣ Προβολές επόμενης εβδομάδας
# =====================================

window = all_data[all_data["week"] > latest_week - N_WEEKS_AGO]
proj, wdef = build_projection(window, next_opps, DECAY_FACTOR_1, DECAY_FACTOR_2)
proj["expected_score"] = predict(proj, params)

# Τρέχουσες τιμές (cr): όχι αυτές της τελευταίας συμμετοχής του κάθε παίκτη
proj = apply_current_prices(proj, get_current_prices(next_week), get_price_history())

wdef["next_opponent"] = wdef["opponent_team_name"].map(next_opps)
wdef = wdef.dropna(subset=["next_opponent"])
wdef.to_csv("data/next_week_defensive_targets.csv", index=False, sep=";")

proj.sort_values("expected_score", ascending=False).to_csv(
    f"data/projections_week{next_week}.csv", index=False, sep=";")

# =====================================
# 4️⃣ Plots
# =====================================

for pos in POSITION_ORDER:
    d = wdef[wdef["position"] == pos].sort_values("defensive_rating", ascending=False)
    if d.empty:
        continue
    norm = plt.Normalize(d["defensive_rating"].min(), d["defensive_rating"].max())
    fig, ax = plt.subplots(figsize=(8, 6))
    bars = ax.barh(d["next_opponent"], d["defensive_rating"], color=plt.cm.Reds(norm(d["defensive_rating"])))
    ax.invert_yaxis()
    for b in bars:
        ax.text(b.get_width() + 0.1, b.get_y() + b.get_height() / 2, f"{b.get_width():.2f}", va="center")
    ax.set_title(f"Position {pos} - Fantasy Targets")
    ax.set_xlabel("Weighted Defensive Rating")
    fig.tight_layout()
    fig.savefig(f"data/plot_{pos}.png")
    plt.close(fig)

# =====================================
# 5️⃣ Top 8 ανά θέση
# =====================================

pd.set_option("display.width", 200)
cols = ["player_name", "team_name", "next_opponent", "cr", "cr_chg", "average_points",
        "matchup_edge", "form", "expected_score"]
for pos in POSITION_ORDER:
    print(f"\n🔥 Top 8 {pos}")
    print(proj[proj["position"] == pos].nlargest(8, "expected_score")[cols].round(2).to_string(index=False))

print("\n✅ Finished successfully.")
