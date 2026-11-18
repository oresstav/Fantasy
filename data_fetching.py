import os
import json
import time
import requests
import pandas as pd

# ==============================
# 🔧 CONFIG (νέο API)
# ==============================

COMPETITION_ID = 49
SCHEDULE_ID = 49
WEEK_OFFSET = 1527        # matchday_id = week + 1527  (matchday 1528 = γύρος 1)
PER_PAGE = 100
MAX_PAGES = 20
ACTIVE_ONLY = True        # active_players=true όπως στο URL που έστειλες
MAX_WEEKS = 40
REQUEST_DELAY = 0.8       # δευτερόλεπτα ανάμεσα σε requests (για να αποφεύγεις το 429)
MAX_RETRIES = 6           # retries σε 429 / 5xx / timeouts, με αυξανόμενη αναμονή

BASE = "https://fantaking-api.dunkest.com/api/v1"
STATS_URL = f"{BASE}/competitions/{COMPETITION_ID}/stats/players/table"
SCHEDULE_URL = BASE + "/schedules/{schedule_id}/matchdays/{matchday_id}?lang=en"

TOKEN_FILE = "dunkest_token.txt"   # ΜΗΝ το ανεβάζεις σε git / μην το στέλνεις σε κανέναν
SITE = "https://euroleaguefantasy.euroleaguebasketball.net"
TIMEOUT = 20


class AuthError(RuntimeError):
    pass


def _load_token():
    tok = os.environ.get("DUNKEST_TOKEN", "")
    if not tok and os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE, encoding="utf-8") as f:
            tok = f.read()
    tok = tok.strip().strip('"')
    if tok.lower().startswith("bearer "):
        tok = tok[7:].strip()
    return tok


def _headers():
    h = {"User-Agent": "Mozilla/5.0", "Accept": "application/json",
         "Origin": SITE, "Referer": SITE + "/"}
    tok = _load_token()
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    return h

_stats_cache = {}
_price_cache = {}      # τιμές ΟΛΩΝ των παικτών (και όσων δεν έπαιξαν) ανά εβδομάδα
_schedule_cache = {}

# Οι ΟΛΟΚΛΗΡΩΜΕΝΕΣ εβδομάδες αποθηκεύονται εδώ και δεν ξανακατεβαίνουν
CACHE_DIR = os.path.join("data", "cache", f"v4_c{COMPETITION_ID}_s{SCHEDULE_ID}_o{WEEK_OFFSET}")


class ApiError(RuntimeError):
    pass


_last_request = 0.0


def _throttle():
    global _last_request
    wait = REQUEST_DELAY - (time.time() - _last_request)
    if wait > 0:
        time.sleep(wait)
    _last_request = time.time()


def _get_json(url, params=None):
    """
    Επιστρέφει JSON, ή None αν το endpoint δεν έχει δεδομένα (π.χ. 404).
    Σε 429/5xx/timeouts κάνει retry και, αν εξαντληθούν, σηκώνει ApiError
    (ΔΕΝ επιστρέφει None, ώστε να μη μείνουν σιωπηλά μισά δεδομένα).
    """
    for attempt in range(MAX_RETRIES + 1):
        _throttle()
        try:
            r = requests.get(url, params=params, headers=_headers(), timeout=TIMEOUT)
            r.raise_for_status()
            return r.json()

        except requests.HTTPError as e:
            resp = e.response
            code = getattr(resp, "status_code", None)

            if code in (401, 403):
                have = "υπάρχει αλλά δεν έγινε δεκτό (έληξε;)" if _load_token() else "ΔΕΝ βρέθηκε"
                raise AuthError(
                    f"HTTP {code}: το API θέλει σύνδεση. Token: {have}.\n"
                    f"Βάλε ένα νέο token στο αρχείο '{TOKEN_FILE}' (ή στη μεταβλητή DUNKEST_TOKEN).\n"
                    "Πώς: συνδέσου στο site -> F12 -> Network -> Fetch/XHR -> κάνε κλικ σε ένα request "
                    "προς fantaking-api.dunkest.com -> Headers -> Request Headers -> αντίγραψε την τιμή "
                    "του 'Authorization' (το κομμάτι μετά το 'Bearer ')."
                ) from None

            if code == 429 or (code is not None and code >= 500):
                if attempt == MAX_RETRIES:
                    raise ApiError(f"HTTP {code} ακόμα και μετά από {MAX_RETRIES} retries: {url}") from None
                ra = str(getattr(resp, "headers", {}).get("Retry-After", ""))
                delay = float(ra) if ra.replace(".", "", 1).isdigit() else min(60, 3 * 2 ** attempt)
                print(f"⏳ HTTP {code} - αναμονή {delay:.0f}s (retry {attempt + 1}/{MAX_RETRIES})")
                time.sleep(delay)
                continue

            print(f"⚠️  HTTP {code}: {url}")
            return None

        except (requests.ConnectionError, requests.Timeout) as e:
            if attempt == MAX_RETRIES:
                raise ApiError(f"Αποτυχία σύνδεσης μετά από {MAX_RETRIES} retries: {e}") from None
            delay = min(60, 3 * 2 ** attempt)
            print(f"⏳ Πρόβλημα σύνδεσης - αναμονή {delay:.0f}s (retry {attempt + 1}/{MAX_RETRIES})")
            time.sleep(delay)

        except ValueError:
            print(f"⚠️  Μη έγκυρο JSON: {url}")
            return None


# ==============================
# Stats
# ==============================

def parse_players(payload) -> pd.DataFrame:
    """{"data": {"columns": [...], "players": [{"id", "row"}]}} -> DataFrame"""
    try:
        columns = payload["data"]["columns"]
        players = payload["data"]["players"]
    except (KeyError, TypeError):
        return pd.DataFrame()

    records = []
    for p in players:
        rec = dict(zip(columns, p["row"]))
        rec["player_id"] = p["id"]
        records.append(rec)

    df = pd.DataFrame(records)
    if df.empty:
        return df

    for c in df.columns:
        if c not in ("name", "position", "team"):
            df[c] = pd.to_numeric(df[c], errors="coerce")   # "-" -> NaN
    return df


def fetch_matchday_stats(matchday_id, stats_type="avg", active_only=ACTIVE_ONLY):
    frames = []
    for page in range(1, MAX_PAGES + 1):
        params = {
            "stats_type": stats_type, "positions": "", "matchdays": matchday_id,
            "search": "", "teams": "", "quotations": "0,30",
            "page": page, "per_page": PER_PAGE,
            "sort_by": "fpt", "sort_order": "desc",
        }
        if active_only is not None:                 # None = χωρίς φίλτρο (όλοι οι παίκτες)
            params["active_players"] = str(active_only).lower()
        payload = _get_json(STATS_URL, params=params)
        if payload is None and frames:
            raise ApiError(f"Μισά δεδομένα για matchday {matchday_id}: απέτυχε η σελίδα {page}.")
        df = parse_players(payload)
        if df.empty:
            break
        frames.append(df)
        if len(df) < PER_PAGE:
            break

    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True).drop_duplicates("player_id")


# ==============================
# Schedule
# ==============================

def _schedule_path(week):
    return os.path.join(CACHE_DIR, f"schedule_week_{week}.json")


def _is_complete(matches):
    return bool(matches) and all(m["status"] == "played" for m in matches)


def _schedule(week):
    """Λίστα από {"home": {...}, "away": {...}, "status": "played"/...}."""
    if week in _schedule_cache:
        return _schedule_cache[week]

    path = _schedule_path(week)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            _schedule_cache[week] = json.load(f)
        return _schedule_cache[week]

    url = SCHEDULE_URL.format(schedule_id=SCHEDULE_ID, matchday_id=week + WEEK_OFFSET)
    payload = _get_json(url)
    matches = []
    try:
        for rnd in payload["data"]["rounds"]:
            for m in rnd["matches"]:
                matches.append({"home": m["home_team"], "away": m["away_team"],
                                "status": str(m.get("status", "")).lower()})
    except (KeyError, TypeError):
        print(f"⚠️  Άκυρο/κενό schedule για week {week}.")
        return []

    _schedule_cache[week] = matches
    if _is_complete(matches):                       # μόνο ολοκληρωμένες εβδομάδες στον δίσκο
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(matches, f)
    return matches


def played_teams(week):
    """Ομάδες (συντομογραφίες, πεζά) των οποίων ο αγώνας της εβδομάδας έχει ήδη παιχτεί."""
    out = set()
    for m in _schedule(week):
        if m["status"] == "played":
            out.add(m["home"]["abbreviation"].lower())
            out.add(m["away"]["abbreviation"].lower())
    return out


def get_next_week_opponents(week):
    """{abbr: opponent_abbr} με πεζά, π.χ. {'pao': 'rmb', 'rmb': 'pao'}"""
    mapping = {}
    for m in _schedule(week):
        h, a = m["home"]["abbreviation"].lower(), m["away"]["abbreviation"].lower()
        mapping[h], mapping[a] = a, h
    return mapping


def get_team_names(week):
    """{abbr: πλήρες όνομα} με πεζά."""
    out = {}
    for m in _schedule(week):
        for t in (m["home"], m["away"]):
            out[t["abbreviation"].lower()] = t["name"].lower()
    return out


# ==============================
# Public API
# ==============================

def _standardize(df):
    return pd.DataFrame({
        "player_id":      df["player_id"],
        "player_name":    df["name"].str.strip().str.lower(),
        "team_name":      df["team"].str.strip().str.lower(),   # συντομογραφία, π.χ. "oly"
        "position_group": df["position"],                       # Guard / Forward / Center
        "pdk":            df["fpt"],
        "cr":             df["quotation"],
        "plus":           df["plus"] if "plus" in df.columns else float("nan"),   # μεταβολή τιμής
        "min":            float("nan"),                         # δεν υπάρχει στο νέο API
    })


def _stats_path(week):
    return os.path.join(CACHE_DIR, f"stats_week_{week}.csv")


API_GROUPS = ("Guard", "Forward", "Center")
dropped_position_labels = set()       # π.χ. {"Coach"} - εμφανίζεται από το main


def _players_only(df):
    """Κρατά μόνο Guard/Forward/Center (αφαιρεί π.χ. τους προπονητές)."""
    is_player = df["position_group"].isin(API_GROUPS)
    dropped_position_labels.update(df.loc[~is_player, "position_group"].dropna().astype(str).unique())
    return df[is_player]


BOX_COLS = ["pts", "reb", "ast", "stl", "tov", "blk", "blka", "fd", "pf", "fg_missed", "ft_missed"]


def _did_not_play(raw):
    """Μηδενικό fantasy score ΚΑΙ μηδενικό box score = δεν έπαιξε."""
    cols = [c for c in BOX_COLS if c in raw.columns]
    if not cols:
        return pd.Series(False, index=raw.index)
    return (raw["fpt"].fillna(0) == 0) & (raw[cols].fillna(0).abs().sum(axis=1) == 0)


def _price_path(week):
    return os.path.join(CACHE_DIR, f"prices_week_{week}.csv")


def get_matchday_data(week):
    if week in _stats_cache:
        return _stats_cache[week].copy()

    path, ppath = _stats_path(week), _price_path(week)
    if os.path.exists(path) and os.path.exists(ppath):
        _stats_cache[week] = _players_only(pd.read_csv(path))
        _price_cache[week] = pd.read_csv(ppath)
        return _stats_cache[week].copy()

    teams_played = played_teams(week)
    if not teams_played:                      # η εβδομάδα δεν έχει αρχίσει: το API γυρνά μηδενικά
        return pd.DataFrame()

    raw = fetch_matchday_stats(week + WEEK_OFFSET)
    if raw.empty:
        return pd.DataFrame()

    # Τιμές: ΟΛΟΙ οι παίκτες (και όσοι δεν έπαιξαν) - η τιμή τους αλλάζει κι αυτή
    std_all = _players_only(_standardize(raw))
    _price_cache[week] = (std_all[["player_id", "cr", "plus", "pdk"]]
                          .dropna(subset=["cr"]).drop_duplicates("player_id").assign(week=week))

    # Στατιστικά: μόνο όσοι έπαιξαν
    raw = raw[~_did_not_play(raw)]
    df = _players_only(_standardize(raw)).dropna(subset=["pdk"])
    df = df[df["team_name"].isin(teams_played)].copy()   # μόνο όσοι έπαιξαν ήδη
    if df.empty:
        return pd.DataFrame()

    df["opponent_team_name"] = df["team_name"].map(get_next_week_opponents(week))
    df["week"] = week
    df["matchday_id"] = week + WEEK_OFFSET

    _stats_cache[week] = df
    if _is_complete(_schedule(week)):         # στον δίσκο μόνο αν παίχτηκαν ΟΛΟΙ οι αγώνες
        os.makedirs(CACHE_DIR, exist_ok=True)
        df.to_csv(path, index=False)
        _price_cache[week].to_csv(ppath, index=False)
    return df.copy()


def get_price_history():
    """Τιμές (cr, plus) όλων των παικτών για κάθε εβδομάδα που έχει φορτωθεί με get_matchday_data."""
    frames = [df for _, df in sorted(_price_cache.items())]
    if not frames:
        return pd.DataFrame(columns=["player_id", "cr", "plus", "pdk", "week"])
    return pd.concat(frames, ignore_index=True)


def get_latest_fantasy_points(week):
    df = get_matchday_data(week)
    if df.empty:
        return pd.DataFrame(columns=["player_id", "player_name", "latest_points", "cr"])
    return df[["player_id", "player_name", "pdk", "cr"]].rename(columns={"pdk": "latest_points"})


def get_latest_week(max_search=MAX_WEEKS):
    """Τελευταία εβδομάδα στην οποία έχει παιχτεί ΤΟΥΛΑΧΙΣΤΟΝ ένας αγώνας (από το status του προγράμματος)."""
    latest = None
    for week in range(1, max_search + 1):
        if not played_teams(week):
            break
        latest = week
    return latest


def get_current_prices(next_week):
    """
    Τρέχουσες τιμές (cr) από το stats API του ΕΠΟΜΕΝΟΥ matchday. Δοκιμάζει:
      1) active_players=true  (ξέρουμε ότι δουλεύει και για μελλοντικό matchday)
      2) χωρίς φίλτρο         (όλοι οι παίκτες, αν το API το δέχεται)
    και ενώνει τα αποτελέσματα. Δεν αποθηκεύεται στην cache.
    """
    frames = []
    for active in (True, None):
        label = "active_players=true" if active else "χωρίς φίλτρο"
        try:
            raw = fetch_matchday_stats(next_week + WEEK_OFFSET, active_only=active)
        except ApiError as e:
            print(f"⚠️  Τιμές ({label}): {e}")
            continue
        print(f"Τιμές API ({label}): {len(raw)} γραμμές για matchday {next_week + WEEK_OFFSET}")
        if not raw.empty:
            frames.append(_players_only(_standardize(raw))[["player_id", "cr"]])

    if not frames:
        return pd.DataFrame(columns=["player_id", "cr_now"])
    return (pd.concat(frames, ignore_index=True).rename(columns={"cr": "cr_now"})
            .dropna().drop_duplicates("player_id"))
