# BBMP data used by the app

These files are built from the CivicResolve training data pack by
`backend/scripts/build_bbmp_data.py`. Rebuild them with:

```
python backend/scripts/build_bbmp_data.py /path/to/civic-resolve-data
```

Then retrain the classifier (needs `pip install -r backend/requirements-train.txt`):

```
python backend/scripts/train_classifier.py
```

| File | What it is | Used by |
|---|---|---|
| `taxonomy.json` | BBMP's 40 complaint categories and 11 departments, with each category's base priority, response-time target and BBMP grievance counts | `app/taxonomy.py`, and a copy in the frontend |
| `wards.csv` | The 243 BBMP wards: number, name, zone, centre point, area | ward lookup |
| `seed_incidents.csv` | 726 example incidents placed on real ward positions. Area names in the descriptions are corrected to the incident's own ward | the seed data |
| `classifier_train.csv`, `classifier_val.csv`, `classifier_test.csv` | Complaint texts labelled with one of the 40 categories and a priority. Train teaches the classifier, val tunes its confidence scores, test only measures it | `scripts/train_classifier.py` |
| `classifier_model.npz` | The trained classifier's weights (made by `scripts/train_classifier.py`) | `app/ai/classifier.py` |
| `classifier_metrics.json` | The classifier's accuracy on the test texts, and its weakest categories | the AI status page |
| `bbmp_knowledge.md` | Statistics from the BBMP grievance data (category shares, seasonality, ratings) | the assistant's knowledge base |

## Sources and licences

- **BBMP citizen grievances**, compiled by Vivek Matthew (Vonter) from BBMP's Sahaaya 2.0
  portal: https://github.com/Vonter/bbmp-citizen-grievances. Open Database License
  (ODbL 1.0); some contents remain BBMP copyright. The category list, grievance counts,
  shares and seasonality here are derived from it, so this folder is shared under ODbL 1.0
  with this credit.
- **BBMP ward boundaries**: DataMeet Municipal Spatial Data,
  https://github.com/datameet/Municipal_Spatial_Data (`Bangalore/BBMP.geojson`). Only each
  ward's centre point and area are kept, not the boundaries. Check that repository's licence
  before publishing the project.
- **Complaint texts** in the incident and classifier files are written to match real BBMP
  categories; they are not copied from real citizens. No staff remarks were used, because
  they contain staff names and phone numbers.
- Response-time targets (`sla_hours`: 24 h high, 72 h medium, 168 h low priority) are the
  app's own defaults, not BBMP figures.
