# EuroLeague Fantasy Projections

Προβλέπει πόσους fantasy πόντους θα κάνει κάθε παίκτης στην επόμενη αγωνιστική,
συνδυάζοντας τον σταθμισμένο μέσο όρο του (με time decay) με το πόσο "αδύναμη" είναι
η άμυνα του αντιπάλου απέναντι στη θέση του.

```
expected_score = average_points * (X + B * matchup_edge + C * (form - 1))
```

Οι παράμετροι X, B, C ξεκινούν από προεπιλεγμένες τιμές και βελτιστοποιούνται αυτόματα
από το ιστορικό (walk-forward, χωρίς leakage) όταν υπάρχουν αρκετά δεδομένα.

## Εγκατάσταση

```bash
pip install -r requirements.txt
```

## Ρύθμιση

1. **Token:** το API του Dunkest απαιτεί σύνδεση. Συνδέσου στο site, άνοιξε F12 -> Network ->
   Fetch/XHR, κάνε κλικ σε request προς `fantaking-api.dunkest.com` και αντίγραψε την τιμή του
   header `Authorization` σε ένα αρχείο `dunkest_token.txt` δίπλα στο `main.py`
   (ή στη μεταβλητή περιβάλλοντος `DUNKEST_TOKEN`). **Το αρχείο δεν ανεβαίνει στο GitHub.**
   Το token λήγει, οπότε θα χρειαστεί να το ανανεώνεις.
2. **Θέσεις παικτών:** βάλε το `data/player_positions.csv` (στήλες `player_name,team_name,position`)
   και τρέξε `python build_positions_map.py`. Παίκτες που δεν αντιστοιχίστηκαν συμπληρώνονται
   στο `data/positions_manual.csv`. Εναλλακτικά, `POSITION_MODE = "api"` στο `features.py`
   (3 θέσεις G/F/C, χωρίς CSV).
3. **Σεζόν:** τα `COMPETITION_ID`, `SCHEDULE_ID`, `WEEK_OFFSET` στην κορυφή του `data_fetching.py`
   αλλάζουν κάθε σεζόν.

## Χρήση

```bash
python main.py
```

Τυπώνει τους 8 καλύτερους παίκτες ανά θέση για την επόμενη αγωνιστική και γράφει τα
αποτελέσματα στον φάκελο `data/`.

## Αρχεία

| Αρχείο | Ρόλος |
|---|---|
| `main.py` | Κύρια ροή |
| `data_fetching.py` | API, retry/throttling, cache στον δίσκο |
| `calculations.py` | Σταθμισμένα averages και defensive rating |
| `features.py` | Projection, μοντέλο, βελτιστοποίηση παραμέτρων |
| `history.py` | Ιστορικό προβλέψεων vs πραγματικών πόντων |
| `build_positions_map.py` | Αντιστοίχιση θέσεων με `player_id` |

## Σημείωση

Χρησιμοποιεί μη επίσημο API για προσωπική χρήση. Έλεγξε τους όρους χρήσης του Dunkest/EuroLeague
Fantasy πριν το μοιραστείς ευρύτερα.
