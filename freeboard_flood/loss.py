import csv
import math
import os

import numpy as np
import pandas as pd

from .fields import find_field

DEFAULT_OCC = "RES1-1SNB"
DEFAULT_FOUND_HT = 1.0
_CURVES = None


def curves():
    global _CURVES
    if _CURVES is None:
        rows = {}
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "depth_damage.csv")
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                rows.setdefault((r["occtype"], r["component"]), []).append(
                    (float(r["depth_above_first_floor_ft"]), float(r["damage_pct"]))
                )
        _CURVES = {k: (np.array([x for x, _ in v]), np.array([y for _, y in v])) for k, v in rows.items()}
    return _CURVES


def resolve_occtype(occ, found_type=""):
    c = curves()
    occ = str(occ or "").strip().upper()
    ft = str(found_type or "").strip().upper()
    candidates = [f"{occ}-{ft}"] if ft else []
    candidates.append(occ)
    parts = occ.split("-")
    candidates += ["-".join(parts[:i]) for i in range(len(parts) - 1, 0, -1)]
    for cand in candidates:
        if (cand, "structure") in c:
            return cand
    return DEFAULT_OCC


def damage_pct(occ, component, depth_ff):
    x, y = curves()[(occ, component)]
    return np.interp(depth_ff, x, y)


def story_factor(occ, stories):
    x, _ = curves()[(occ, "structure")]
    represented = math.ceil(x[-1] / 9.0)
    s = np.asarray(stories, dtype="float64")
    return np.where(np.isfinite(s) & (s > represented), represented / np.where(s > 0, s, 1), 1.0)


def building_inputs(b, label, fields_cfg, log):
    val_f = find_field(b, "structure_value", label, fields_cfg.get("structure_value"), required=False)
    if not val_f:
        return None
    cont_f = find_field(b, "content_value", label, fields_cfg.get("content_value"), required=False)
    occ_f = find_field(b, "occupancy", label, fields_cfg.get("occupancy"), required=False)
    fh_f = find_field(b, "foundation_height", label, fields_cfg.get("foundation_height"), required=False)
    ftype_f = find_field(b, "foundation_type", label, fields_cfg.get("foundation_type"), required=False)
    st_f = find_field(b, "num_stories", label, fields_cfg.get("num_stories"), required=False)
    cat_f = find_field(b, "damage_category", label, fields_cfg.get("damage_category"), required=False)

    def num(f, fill):
        if not f:
            return np.full(len(b), fill)
        return pd.to_numeric(b[f], errors="coerce").fillna(fill).to_numpy("float64")

    occ_raw = b[occ_f].fillna("").astype(str).to_numpy() if occ_f else np.full(len(b), DEFAULT_OCC)
    ftype = b[ftype_f].fillna("").astype(str).to_numpy() if ftype_f else np.full(len(b), "")
    lookup = {}
    occ = np.array([lookup.setdefault((o, t), resolve_occtype(o, t)) for o, t in zip(occ_raw, ftype)])
    if not occ_f:
        log.warning(
            f"{label} has no occupancy field (such as OCCTYPE); every building uses the one-story home damage curve."
        )
    if not fh_f:
        log.warning(f"{label} has no foundation height field (such as FOUND_HT); {DEFAULT_FOUND_HT:g} ft is assumed.")
    unknown = sorted(
        {o for o, r in zip(occ_raw, occ) if o and r == DEFAULT_OCC and not o.upper().startswith(DEFAULT_OCC)}
    )
    if unknown:
        log.warning(
            f"No damage curve for occupancy {', '.join(unknown[:6])}{'…' if len(unknown) > 6 else ''}; the one-story "
            "home curve was used."
        )
    category = b[cat_f].fillna("").astype(str).to_numpy() if cat_f else np.array([o.split("-")[0][:3] for o in occ])
    return {
        "value_field": val_f,
        "content_field": cont_f,
        "struct_val": num(val_f, 0.0),
        "cont_val": num(cont_f, 0.0) if cont_f else np.zeros(len(b)),
        "occ": occ,
        "found_ht": num(fh_f, DEFAULT_FOUND_HT),
        "stories": num(st_f, np.nan),
        "category": category,
    }


def event_loss(inp, depth_ft):
    n = len(depth_ft)
    s_loss, c_loss = np.zeros(n), np.zeros(n)
    wet = np.isfinite(depth_ft) & (depth_ft > 0)
    if not wet.any():
        return s_loss, c_loss
    dff = depth_ft - inp["found_ht"]
    for occ in np.unique(inp["occ"][wet]):
        m = wet & (inp["occ"] == occ)
        k = story_factor(occ, inp["stories"][m])
        s_loss[m] = damage_pct(occ, "structure", dff[m]) / 100.0 * inp["struct_val"][m] * k
        c_loss[m] = damage_pct(occ, "contents", dff[m]) / 100.0 * inp["cont_val"][m] * k
    return s_loss, c_loss


def expected_annual(losses, events):
    ev = sorted(events, key=lambda e: e.annual_chance, reverse=True)
    total = np.zeros_like(next(iter(losses.values())), dtype="float64")
    for a, b in zip(ev, ev[1:]):
        total += (a.annual_chance - b.annual_chance) * (losses[a.name] + losses[b.name]) / 2.0
    total += ev[-1].annual_chance * losses[ev[-1].name]
    return total
