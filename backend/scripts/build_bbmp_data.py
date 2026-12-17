"""
Build the app's BBMP data files from the CivicResolve training data pack.

    python backend/scripts/build_bbmp_data.py /path/to/civic-resolve-data

Reads the pack (classifier/, seed/, report/) and writes backend/app/data/bbmp/:

  taxonomy.json          40 complaint categories and 11 departments: names, department,
                         base priority, response-time target, real BBMP volume, seasonality
  wards.csv              243 BBMP wards: number, name, zone, centre point, area
  seed_incidents.csv     726 sample incidents, with the area named in each description
                         corrected to the ward its map point is in (see fix_area_names)
  classifier_train.csv   labelled complaint texts (category and priority) the classifier
                         learns from; classifier_val.csv tunes its confidence scores
  classifier_test.csv    held-out texts used only to measure it
  bbmp_knowledge.md      BBMP statistics written out for the assistant's knowledge base

Run it again whenever the data pack changes; it overwrites those files.
"""

from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "app" / "data" / "bbmp"

# Display names for the 40 labels in label_map.json.
CATEGORY_NAMES = {
    "air_noise_pollution": "Air or noise pollution",
    "construction_debris": "Construction debris on road",
    "construction_noise": "Construction noise",
    "dead_animal": "Dead animal",
    "dengue_case_reported": "Dengue case reported",
    "dog_bite": "Dog bite",
    "dustbin_overflow": "Dustbin overflowing",
    "fallen_tree": "Fallen tree",
    "footpath_damaged": "Damaged footpath",
    "footpath_encroachment": "Footpath encroachment",
    "garbage_burning": "Garbage burning",
    "garbage_dump": "Garbage dump",
    "garbage_vehicle_not_arrived": "Garbage vehicle not arrived",
    "illegal_banner": "Illegal banner or flex",
    "injured_animal": "Injured animal",
    "lake_pollution": "Lake pollution",
    "mosquito_menace": "Mosquito menace",
    "new_streetlight_required": "New streetlight required",
    "open_junction_box_live_wire": "Open junction box or live wire",
    "overhanging_cables": "Overhanging cables",
    "park_maintenance": "Park maintenance",
    "pothole": "Pothole",
    "public_toilet_issue": "Public toilet problem",
    "public_urination": "Public urination",
    "road_cutting_not_restored": "Road cutting not restored",
    "roadside_drain_blocked": "Roadside drain blocked",
    "sewage_in_drain": "Sewage in storm drain",
    "snake_monkey_bird": "Snake, monkey or bird",
    "stray_cattle": "Stray cattle",
    "stray_dog_menace": "Stray dog menace",
    "streetlight_not_working": "Streetlight not working",
    "streetlight_on_daytime": "Streetlight on during the day",
    "swd_blocked_overflow": "Storm water drain blocked or overflowing",
    "sweeping_not_done": "Sweeping not done",
    "tree_branch_obstruction": "Tree branches obstructing",
    "unauthorized_construction": "Unauthorised construction",
    "unhygienic_eatery": "Unhygienic eatery",
    "unsafe_hoarding": "Unsafe hoarding",
    "water_leakage_on_road": "Water leakage on road",
    "water_stagnation": "Water stagnation",
}

# Short code, map colour and a one-line description for each department.
DEPARTMENTS = {
    "Advertisement": ("ADV", "#db2777", "Banners, flex boards and hoardings"),
    "Animal Husbandry": ("ANH", "#a16207", "Stray and injured animals, dog bites"),
    "Electrical": ("ELE", "#ca8a04", "Streetlights, junction boxes and live wires"),
    "Forest and Trees": ("FOR", "#15803d", "Fallen trees, branches, snakes, monkeys and birds"),
    "Health": ("HLT", "#dc2626", "Mosquitoes, dengue, pollution and eateries"),
    "Parks and Lakes": ("PKL", "#0891b2", "Parks and lakes"),
    "Roads and Infrastructure": ("RDS", "#ea580c", "Potholes, footpaths, road cuttings, roadside drains and debris"),
    "Sanitation": ("SAN", "#64748b", "Public toilets and public urination"),
    "Solid Waste Management": ("SWM", "#7c3aed", "Garbage collection, dumps, burning and sweeping"),
    "Storm Water Drain": ("SWD", "#1d4ed8", "Storm water drains, overflow and sewage"),
    "Town Planning": ("TPL", "#0f766e", "Unauthorised construction and construction noise"),
}

# Response-time target in hours for each base priority. BBMP does not publish one per
# category, so these are the app's own defaults; change them here.
SLA_HOURS = {"high": 24, "medium": 72, "low": 168}

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def read_csv(path: Path):
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, rows, fields):
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def build_taxonomy(pack: Path) -> dict:
    labels = json.loads((pack / "classifier" / "label_map.json").read_text())
    seasonality = {r["sub_category"].lower(): [float(r[m]) for m in MONTHS]
                   for r in read_csv(pack / "report" / "bbmp_seasonality_pct_by_month.csv")}
    assert set(labels["label"]) == set(CATEGORY_NAMES), "label_map.json labels changed"
    assert set(labels["department"]) == set(DEPARTMENTS), "label_map.json departments changed"

    categories = []
    for key in sorted(CATEGORY_NAMES, key=lambda k: (labels["label_to_department"][k], CATEGORY_NAMES[k])):
        subs = labels["label_to_bbmp_subcategories"][key]
        curves = [seasonality[s.lower()] for s in subs if s.lower() in seasonality]
        priority = labels["label_base_priority"][key]
        categories.append({
            "key": key,
            "name": CATEGORY_NAMES[key],
            "department": labels["label_to_department"][key],
            "priority": priority,
            "sla_hours": SLA_HOURS[priority],
            "bbmp_subcategories": subs,
            "bbmp_grievances": labels["label_real_bbmp_count"][key],
            # Share of the year's complaints in each month (Jan..Dec), where BBMP data has it.
            "seasonality_pct": [round(sum(c[i] for c in curves) / len(curves), 1) for i in range(12)] if curves else None,
        })
    departments = [{"name": n, "code": c, "color": col, "description": d} for n, (c, col, d) in DEPARTMENTS.items()]
    return {
        "source": "CivicResolve training data pack, built from BBMP citizen grievances "
                  "(Vonter/bbmp-citizen-grievances, ODbL 1.0). See README.md in this folder.",
        "departments": departments,
        "categories": categories,
    }


def fix_area_names(rows, ward_names):
    """Make each description name the ward its map point is in.

    The pack's descriptions were written with an area picked independently of the point,
    so most name a different ward (for example a point in Thanisandra described as
    "3rd Cross, 7th Main, Sunkadakatte"). Any other ward's name in the text is replaced
    with the incident's own ward. Returns the number of descriptions changed.
    """
    by_length = sorted(ward_names, key=len, reverse=True)
    changed = 0
    for r in rows:
        text, ward = r["description"], r["ward"]
        for name in by_length:
            if name != ward and name not in ward:
                text = re.sub(rf"\b{re.escape(name)}\b", ward, text)
        if text != r["description"]:
            r["description"] = text
            changed += 1
    return changed


def build_knowledge(pack: Path, taxonomy: dict) -> str:
    rep = pack / "report"
    lines = ["# BBMP grievance statistics (Bengaluru)", "",
             "Source: BBMP citizen grievances from the Sahaaya 2.0 portal, compiled by Vonter "
             "(github.com/Vonter/bbmp-citizen-grievances, ODbL 1.0). Historical snapshot, "
             "February 2020 to December 2026; not live data.", ""]

    years = read_csv(rep / "bbmp_yearly_volume.csv")
    total = sum(int(float(r[list(r)[1]])) for r in years)
    lines += [f"## Volume", "", f"BBMP received about {total:,} citizen grievances in this period. By year: "
              + "; ".join(f"{r[list(r)[0]]}: {int(float(r[list(r)[1]])):,}" for r in years) + ".", ""]

    lines += ["## Main categories", ""]
    for r in read_csv(rep / "bbmp_category_share.csv"):
        name = " ".join(r["category"].split())  # the source has stray double spaces
        lines.append(f"- {name[0].upper() + name[1:]}: {int(r['grievances']):,} grievances ({r['share_pct']}% of all).")
    lines += ["", "## Most common complaint types", ""]
    for r in read_csv(rep / "bbmp_top_subcategories.csv")[:15]:
        lines.append(f"- {r['sub_category']}: {int(r['grievances']):,} ({r['share_pct']}%).")

    lines += ["", "## Seasonal patterns", "",
              "Share of each complaint type's yearly total that arrives in each month:", ""]
    for r in read_csv(rep / "bbmp_seasonality_pct_by_month.csv"):
        peak = max(MONTHS, key=lambda m: float(r[m]))
        lines.append(f"- {r['sub_category']}: peaks in {peak} ({r[peak]}%); "
                     + ", ".join(f"{m} {r[m]}%" for m in MONTHS) + ".")

    lines += ["", "## How complaints are reported", ""]
    for r in read_csv(rep / "bbmp_channel_share.csv"):
        vals = list(r.values())
        lines.append(f"- {vals[0].strip()}: {vals[-1]}%.")
    lines += ["", "## Status of grievances", ""]
    for r in read_csv(rep / "bbmp_status_share.csv"):
        lines.append(f"- {r['status']}: {int(r['grievances']):,} ({r['share_pct']}%).")
    lines += ["", "## Wards with the most grievances", ""]
    for r in read_csv(rep / "bbmp_top_wards.csv")[:10]:
        lines.append(f"- {r['ward']}: {int(r['grievances']):,}.")

    lines += ["", "## Departments and response-time targets in CivicResolve", ""]
    for c in taxonomy["categories"]:
        lines.append(f"- {c['name']}: {c['department']} department, {c['priority']} priority, "
                     f"target {c['sla_hours']} hours. BBMP received {c['bbmp_grievances']:,} such grievances.")
    lines += ["", "These response-time targets are CivicResolve defaults, not official BBMP figures.", ""]
    return "\n".join(lines)


def main(pack: Path) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    taxonomy = build_taxonomy(pack)
    (OUT / "taxonomy.json").write_text(json.dumps(taxonomy, indent=2, ensure_ascii=False) + "\n")

    wards = read_csv(pack / "seed" / "wards.csv")
    write_csv(OUT / "wards.csv", wards, ["ward_no", "ward_name", "zone", "lat", "lon", "area_km2"])

    seed = read_csv(pack / "seed" / "seed_incidents.csv")
    changed = fix_area_names(seed, [w["ward_name"] for w in wards])
    write_csv(OUT / "seed_incidents.csv", seed, list(seed[0].keys()))

    for split in ("train", "val", "test"):
        rows = read_csv(pack / "classifier" / f"{split}.csv")
        write_csv(OUT / f"classifier_{split}.csv", rows, ["text", "label", "priority"])

    (OUT / "bbmp_knowledge.md").write_text(build_knowledge(pack, taxonomy))
    print(f"Wrote {OUT}: {len(taxonomy['categories'])} categories, {len(wards)} wards, "
          f"{len(seed)} incidents ({changed} area names corrected).")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
