"""Build the processed static bundle (data/bundle/) from raw downloads (data/raw/).

Usage: uv run --group data python tools/data/build_bundle.py

Works entirely offline from data/raw/. Fails loudly on any schema or FIPS mismatch.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import sys
import tomllib
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import scipy.sparse as sp
import shapely
from shapely.geometry import mapping

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

from plague.data.contact import aggregate, make_reciprocal, reciprocity_error  # noqa: E402

RAW = ROOT / "data" / "raw"
OUT = ROOT / "data" / "bundle"
SOURCES = ROOT / "tools" / "data" / "sources.toml"

BUNDLE_VERSION = "2020.1"
ALBERS = "EPSG:5070"
AGE_GROUPS = ["0-17", "18-39", "40-64", "65-79", "80+"]
PREM_BANDS = [
    "0 to 4", "5 to 9", "10 to 14", "15 to 19", "20 to 24", "25 to 29", "30 to 34", "35 to 39",
    "40 to 44", "45 to 49", "50 to 54", "55 to 59", "60 to 64", "65 to 69", "70 to 74", "75+",
]  # fmt: skip
GEOJSON_MAX_BYTES = 6_000_000


class BuildError(RuntimeError):
    pass


def require(cond: bool, msg: str) -> None:
    if not cond:
        raise BuildError(msg)


def raw(name: str) -> Path:
    p = RAW / name
    require(p.exists(), f"missing raw file {p}; run tools/data/fetch.py (or download manually)")
    return p


# --------------------------------------------------------------------------------------------
# Geography and population
# --------------------------------------------------------------------------------------------


def load_geography(cfg: dict, states: list[str]) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    counties = gpd.read_file(f"zip://{raw(cfg['sources']['county_boundaries']['file'])}")
    counties = counties[counties["STATEFP"].isin(states)].copy()
    require(counties["GEOID"].is_unique, "duplicate county GEOIDs in boundary file")
    states_gdf = gpd.read_file(f"zip://{raw(cfg['sources']['state_boundaries']['file'])}")
    states_gdf = states_gdf[states_gdf["STATEFP"].isin(states)].copy()
    require(len(states_gdf) == len(states), f"expected {len(states)} states, got {len(states_gdf)}")
    counties = counties.to_crs(ALBERS)
    states_gdf = states_gdf.to_crs(ALBERS)
    return counties.sort_values("GEOID").reset_index(drop=True), states_gdf.sort_values("STATEFP")


def load_population(cfg: dict, states: list[str]) -> tuple[pd.DataFrame, np.ndarray]:
    """Return (per-county model-group populations, national population by Prem band split)."""
    frames = []
    tmpl = cfg["sources"]["population"]["file_template"]
    for st in states:
        df = pd.read_csv(raw(tmpl.format(state=st)), encoding="latin-1", dtype={"STATE": str})
        frames.append(df)
    df = pd.concat(frames, ignore_index=True)
    df = df[df["YEAR"] == 14].copy()  # July 1, 2020 estimate
    df["fips"] = df["STATE"].astype(str).str.zfill(2) + df["COUNTY"].astype(str).str.zfill(3)
    require(df["fips"].is_unique, "duplicate FIPS in population data")
    under18 = df["POPESTIMATE"] - df["AGE18PLUS_TOT"]
    groups = pd.DataFrame(
        {
            "fips": df["fips"],
            "g0": under18,
            "g1": df["AGE1824_TOT"] + df["AGE2529_TOT"] + df["AGE3034_TOT"] + df["AGE3539_TOT"],
            "g2": df["AGE4044_TOT"] + df["AGE4564_TOT"],
            "g3": df["AGE6569_TOT"] + df["AGE7074_TOT"] + df["AGE7579_TOT"],
            "g4": df["AGE8084_TOT"] + df["AGE85PLUS_TOT"],
            "total": df["POPESTIMATE"],
        }
    )
    gsum = groups[["g0", "g1", "g2", "g3", "g4"]].sum(axis=1)
    require(bool((gsum == groups["total"]).all()), "age groups do not sum to total population")
    require(bool((groups["total"] > 0).all()), "county with zero population")

    # National membership matrix: Prem band (16) x model group (5), in people.
    s = df.sum(numeric_only=True)
    pop15_17 = s["POPESTIMATE"] - s["AGE18PLUS_TOT"] - s["AGE04_TOT"] - s["AGE59_TOT"]
    pop15_17 -= s["AGE1014_TOT"]
    m = np.zeros((16, 5))
    m[0, 0], m[1, 0], m[2, 0] = s["AGE04_TOT"], s["AGE59_TOT"], s["AGE1014_TOT"]
    m[3, 0], m[3, 1] = pop15_17, s["AGE1519_TOT"] - pop15_17
    for k, col in zip(range(4, 8), ["AGE2024", "AGE2529", "AGE3034", "AGE3539"], strict=True):
        m[k, 1] = s[f"{col}_TOT"]
    for k, col in zip(
        range(8, 13), ["AGE4044", "AGE4549", "AGE5054", "AGE5559", "AGE6064"], strict=True
    ):
        m[k, 2] = s[f"{col}_TOT"]
    m[13, 3], m[14, 3], m[15, 3] = s["AGE6569_TOT"], s["AGE7074_TOT"], s["AGE7579_TOT"]
    m[15, 4] = s["AGE8084_TOT"] + s["AGE85PLUS_TOT"]
    require(abs(m.sum() - s["POPESTIMATE"]) < 0.5, "band membership does not sum to population")
    require(bool((m >= 0).all()), "negative band membership")
    return groups.set_index("fips"), m


# --------------------------------------------------------------------------------------------
# Contact matrix
# --------------------------------------------------------------------------------------------


def build_contact_matrix(cfg: dict, membership: np.ndarray) -> dict:
    df = pd.read_csv(raw(cfg["sources"]["contact_matrix"]["file"]))
    df = df[
        (df["iso3c"] == "USA") & (df["setting"] == "overall") & (df["location_contact"] == "all")
    ]
    require(len(df) == 256, f"expected 256 USA contact entries, got {len(df)}")
    idx = {b: i for i, b in enumerate(PREM_BANDS)}
    c = np.zeros((16, 16))
    # age_contactor = the individual (row); age_cotactee [sic] = their contacts (column).
    for row in df.itertuples(index=False):
        c[idx[row.age_contactor], idx[row.age_cotactee]] = row.mean_number_of_contacts
    n = membership.sum(axis=1)
    raw_err = reciprocity_error(c, n)
    c_rec = make_reciprocal(c, n)
    agg = aggregate(c_rec, membership)
    n_groups = membership.sum(axis=0)
    err = reciprocity_error(agg, n_groups)
    require(err < 1e-9, f"aggregated contact matrix not reciprocal (err={err})")
    return {
        "age_groups": AGE_GROUPS,
        "matrix": agg.tolist(),
        "orientation": "matrix[a][b] = mean daily contacts of an age-a person with age-b people",
        "source_bands": PREM_BANDS,
        "band_membership": membership.tolist(),
        "group_population_weights": n_groups.tolist(),
        "raw_reciprocity_error": raw_err,
        "notes": (
            "Prem et al. (2021) USA all-locations matrix, made reciprocal at US July 2020 "
            "population weights, then aggregated to 5 groups. Prem's 75+ band is split into the "
            "75-79 part (65-79 group) and 80+ part, both using the 75+ contact rates. The 15-19 "
            "band is split at 18 using Census 15-17 and 18-19 counts."
        ),
    }


# --------------------------------------------------------------------------------------------
# Commuting
# --------------------------------------------------------------------------------------------


def ct_region_to_county(cfg: dict) -> dict[str, dict[str, float]]:
    """Allocation of each CT planning region to 2020 counties, weighted by town population."""
    xw = pd.read_excel(raw(cfg["sources"]["ct_crosswalk"]["file"]), dtype=str)
    xw.columns = [c.split("\n")[0] for c in xw.columns]
    # Drop blank trailer rows and "County subdivisions not defined" (water, population 0).
    xw = xw[xw["COUSUBFP"].notna() & (xw["COUSUBFP"] != "00000")].copy()
    xw["old"] = "09" + xw["OLD_COUNTYFP"]
    xw["new"] = "09" + xw["NEW_COUNTYFP"]
    towns = pd.read_csv(
        raw(cfg["sources"]["ct_town_population"]["file"]), dtype=str, encoding="latin-1"
    )
    towns = towns[towns["SUMLEV"] == "061"]
    towns = towns.assign(pop=towns["POPESTIMATE2020"].astype(float))
    pop_by_cousub = towns.groupby("COUSUB")["pop"].sum()
    xw["pop"] = xw["COUSUBFP"].map(pop_by_cousub)
    require(not xw["pop"].isna().any(), "CT towns missing from subcounty population file")
    alloc: dict[str, dict[str, float]] = {}
    for region, g in xw.groupby("new"):
        tot = g["pop"].sum()
        alloc[region] = (g.groupby("old")["pop"].sum() / tot).to_dict()
    return alloc


def build_commute(cfg: dict, fips_index: dict[str, int], states: list[str]) -> tuple:
    df = pd.read_excel(raw(cfg["sources"]["commuting"]["file"]), header=None, skiprows=8, dtype=str)
    df = df.dropna(subset=[8])
    df.columns = ["rs", "rc", "rsn", "rcn", "ws", "wc", "wsn", "wcn", "workers", "moe"]
    df["workers"] = df["workers"].astype(float)
    df["res"] = df["rs"].str.zfill(2) + df["rc"].str.zfill(3)
    # Workplace state codes are 3-digit; 0SS for US states, 3xx/NaN for foreign destinations.
    us_work = df["ws"].notna() & df["ws"].str.match(r"^0\d\d$") & df["wc"].notna()
    df["work"] = np.where(us_work, df["ws"].str[1:] + df["wc"].fillna("").str.zfill(3), "")
    res_in = df["rs"].isin(states)
    work_cont = df["work"].str[:2].isin(states) & us_work
    dropped_foreign = float(df.loc[res_in & ~work_cont, "workers"].sum())
    d = df[res_in & work_cont][["res", "work", "workers"]]

    # Crosswalk Connecticut planning regions -> 2020 counties (spec 6.2: crosswalk or abort).
    # Each flow touching a region is split by the region's town-population allocation; for
    # region->region flows the split is the product of both allocations (independence).
    ct_note = None
    if (d["res"].str.startswith("091") | d["work"].str.startswith("091")).any():
        alloc = ct_region_to_county(cfg)

        def expand(col: str, frame: pd.DataFrame) -> pd.DataFrame:
            parts = []
            is_region = frame[col].isin(alloc)
            parts.append(frame[~is_region])
            for region, shares in alloc.items():
                sub = frame[frame[col] == region]
                for county, share in shares.items():
                    parts.append(sub.assign(**{col: county, "workers": sub["workers"] * share}))
            return pd.concat(parts, ignore_index=True)

        before = d["workers"].sum()
        d = expand("work", expand("res", d))
        d = d.groupby(["res", "work"], as_index=False)["workers"].sum()
        require(abs(d["workers"].sum() - before) < 1e-3 * before, "CT crosswalk lost workers")
        ct_note = "CT planning-region flows crosswalked to 2020 counties by town population"

    unknown = (set(d["res"]) | set(d["work"])) - set(fips_index)
    require(not unknown, f"commuting FIPS not in county set (vintage mismatch?): {sorted(unknown)}")
    missing_res = set(fips_index) - set(d["res"])
    require(not missing_res, f"counties with no commuting rows: {sorted(missing_res)[:20]}")
    off = d[d["res"] != d["work"]]
    rows = off["res"].map(fips_index).to_numpy()
    cols = off["work"].map(fips_index).to_numpy()
    n = len(fips_index)
    mat = sp.csr_matrix(
        (off["workers"].to_numpy(dtype=np.float32), (rows, cols)), shape=(n, n), dtype=np.float32
    )
    mat.sum_duplicates()
    stats = {
        "total_workers_continental": float(d["workers"].sum()),
        "cross_county_workers": float(off["workers"].sum()),
        "dropped_workers_outside_continental_us": dropped_foreign,
        "nonzero_pairs": int(mat.nnz),
        "connecticut": ct_note,
    }
    return mat, stats


# --------------------------------------------------------------------------------------------
# Air travel
# --------------------------------------------------------------------------------------------


def build_air(
    cfg: dict,
    counties: gpd.GeoDataFrame,
    pop_total: np.ndarray,
    state_abbrs: set[str],
) -> dict:
    air = cfg["settings"]["air"]
    enp = pd.read_excel(raw(cfg["sources"]["enplanements"]["file"]))
    enp = enp.rename(columns={"Locid": "code", "ST": "st", "CY 19 Enplanements": "pax"})
    require({"code", "st", "pax"} <= set(enp.columns), "unexpected FAA enplanement columns")
    enp = enp[enp["st"].isin(state_abbrs)].dropna(subset=["pax"])
    enp = enp.sort_values("pax", ascending=False).head(int(air["airport_count"]))
    enp = enp.reset_index(drop=True)

    oa = pd.read_csv(raw(cfg["sources"]["airports"]["file"]), keep_default_na=False)
    oa = oa[oa["iso_country"] == "US"]
    by_local = {r.local_code: r for r in oa.itertuples() if r.local_code}
    by_iata = {r.iata_code: r for r in oa.itertuples() if r.iata_code}
    by_ident = {r.ident: r for r in oa.itertuples()}
    by_keyword: dict[str, object] = {}
    for r in oa.itertuples():
        if r.type in ("large_airport", "medium_airport", "small_airport"):
            for kw in str(r.keywords).replace(";", ",").split(","):
                by_keyword.setdefault(kw.strip(), r)
    recs = []
    for r in enp.itertuples():
        # FAA 2019 location IDs; some airports were renamed/recoded since (e.g. PBI -> DJT), so
        # fall back to the ICAO ident (K + code) and then to OurAirports keywords.
        a = (
            by_local.get(r.code)
            or by_iata.get(r.code)
            or by_ident.get("K" + r.code)
            or by_keyword.get(r.code)
        )
        require(a is not None, f"airport {r.code} not found in OurAirports")
        recs.append(
            {
                "code": r.code,
                "name": a.name,
                "lat": float(a.latitude_deg),
                "lon": float(a.longitude_deg),
                "annual_pax": float(r.pax),
            }
        )
    ap = gpd.GeoDataFrame(
        recs,
        geometry=gpd.points_from_xy([x["lon"] for x in recs], [x["lat"] for x in recs]),
        crs="EPSG:4326",
    ).to_crs(ALBERS)
    joined = gpd.sjoin_nearest(ap, counties[["geometry"]], how="left")
    joined = joined[~joined.index.duplicated()]
    for i, rec in enumerate(recs):
        rec["county_index"] = int(joined.loc[i, "index_right"])

    axy = np.column_stack([ap.geometry.x, ap.geometry.y]) / 1000.0  # km
    pax = np.array([r["annual_pax"] for r in recs])
    p = len(recs)
    dist_ap = np.linalg.norm(axy[:, None, :] - axy[None, :, :], axis=2)

    od_path = RAW / cfg["sources"]["air_od"]["file"]
    if od_path.exists():
        method = "od_survey"
        bts = pd.read_csv(od_path)
        bts.columns = [c.upper() for c in bts.columns]
        code_idx = {r["code"]: i for i, r in enumerate(recs)}
        bts = bts[bts["ORIGIN"].isin(code_idx) & bts["DEST"].isin(code_idx)]
        od = np.zeros((p, p))
        np.add.at(
            od,
            (bts["ORIGIN"].map(code_idx).to_numpy(), bts["DEST"].map(code_idx).to_numpy()),
            bts["PASSENGERS"].to_numpy(dtype=float),
        )
        np.fill_diagonal(od, 0.0)
        require(od.sum() > 0, "BTS OD file has no flows between selected airports")
    else:
        method = "gravity_fallback"
        gamma = float(air["gravity_gamma"])
        min_km = float(air.get("gravity_min_km", 0.0))
        with np.errstate(divide="ignore"):
            od = np.outer(pax, pax) / np.power(np.maximum(dist_ap, 1.0), gamma)
        od[dist_ap < min_km] = 0.0
        np.fill_diagonal(od, 0.0)
        od *= pax.sum() / od.sum()

    # County -> airport weights.
    cxy = (
        np.column_stack(
            [counties.geometry.centroid.x.to_numpy(), counties.geometry.centroid.y.to_numpy()]
        )
        / 1000.0
    )
    dist_ca = np.linalg.norm(cxy[:, None, :] - axy[None, :, :], axis=2)  # (C, P)
    radius = float(air["catchment_km"])
    decay = float(air["catchment_decay_km"])
    taper = float(air["remote_taper_km"])
    w = np.where(dist_ca <= radius, pax[None, :] * np.exp(-dist_ca / decay), 0.0)
    rs = w.sum(axis=1)
    inside = rs > 0
    w[inside] /= rs[inside, None]
    remote = np.flatnonzero(~inside)
    nearest = dist_ca[remote].argmin(axis=1)
    w[remote, nearest] = np.exp(-(dist_ca[remote, nearest] - radius) / taper)
    weights = sp.csr_matrix(w.astype(np.float32))

    total_enplanements = float(pax.sum())
    annual_od_trips = total_enplanements * float(air["od_trips_per_enplanement"])
    return {
        "airports": recs,
        "od": od.astype(np.float32),
        "weights": weights,
        "meta": {
            "method": method,
            "airport_count": p,
            "total_enplanements_selected": total_enplanements,
            "annual_domestic_od_trips": annual_od_trips,
            "od_trips_per_capita": annual_od_trips / float(pop_total.sum()),
            "counties_with_airport_in_catchment": int(inside.sum()),
            "counties_remote_tapered": len(remote),
            "settings": air,
        },
    }


# --------------------------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------------------------


def round_coords(geom, ndigits: int):
    return shapely.set_precision(geom, 10 ** (-ndigits))


def write_geojson(path: Path, features: list[dict]) -> int:
    fc = {"type": "FeatureCollection", "features": features}
    text = json.dumps(fc, separators=(",", ":"))
    path.write_text(text)
    return len(text.encode())


def geo_features(
    gdf: gpd.GeoDataFrame, id_col: str, props: list[str], tolerance_km: float
) -> list[dict]:
    feats = []
    for row in gdf.itertuples():
        g = shapely.affinity.scale(row.geometry, 0.001, 0.001, origin=(0, 0))
        if tolerance_km > 0:
            g = g.simplify(tolerance_km, preserve_topology=True)
        g = round_coords(g, 2)
        feats.append(
            {
                "type": "Feature",
                "id": getattr(row, id_col),
                "properties": {k: getattr(row, k) for k in props},
                "geometry": mapping(g),
            }
        )
    return feats


def main() -> int:
    with SOURCES.open("rb") as f:
        cfg = tomllib.load(f)
    states = cfg["settings"]["states"]
    manifest_path = RAW / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {}

    print("geography ...")
    counties, states_gdf = load_geography(cfg, states)
    print("population ...")
    groups, membership = load_population(cfg, states)

    geo_fips = set(counties["GEOID"])
    pop_fips = set(groups.index)
    require(
        geo_fips == pop_fips,
        f"county sets differ: geometry-only={sorted(geo_fips - pop_fips)}, "
        f"population-only={sorted(pop_fips - geo_fips)}",
    )
    fips = counties["GEOID"].tolist()
    fips_index = {f: i for i, f in enumerate(fips)}
    c = len(fips)
    pop = groups.loc[fips, ["g0", "g1", "g2", "g3", "g4"]].to_numpy(dtype=np.int64)
    require(bool((pop.sum(axis=1) > 0).all()), "county with zero population")
    require(pop.max() < 2**31, "population overflows int32")

    print("contact matrix ...")
    contact = build_contact_matrix(cfg, membership)
    print("commuting ...")
    commute, commute_stats = build_commute(cfg, fips_index, states)
    print("air travel ...")
    abbrs = set(states_gdf["STUSPS"])
    air = build_air(cfg, counties, pop.sum(axis=1), abbrs)

    # Mobility sanity: commuting share of contact time must leave T_ii > 0.5 at defaults.
    out_workers = np.asarray(commute.sum(axis=1)).ravel()
    max_out_frac = float((out_workers / pop.sum(axis=1)).max())

    print("writing bundle ...")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "geometry").mkdir(exist_ok=True)
    state_name = dict(zip(states_gdf["STATEFP"], states_gdf["NAME"], strict=True))
    state_abbr = dict(zip(states_gdf["STATEFP"], states_gdf["STUSPS"], strict=True))
    cent = counties.geometry.centroid
    county_records = [
        {
            "index": i,
            "fips": f,
            "name": counties.loc[i, "NAMELSAD"],
            "state_fips": f[:2],
            "state_abbr": state_abbr[f[:2]],
            "centroid": [round(cent.iloc[i].x / 1000, 3), round(cent.iloc[i].y / 1000, 3)],
            "area_km2": round(float(counties.geometry.iloc[i].area) / 1e6, 3),
        }
        for i, f in enumerate(fips)
    ]
    (OUT / "counties.json").write_text(json.dumps(county_records, separators=(",", ":")))
    (OUT / "states.json").write_text(
        json.dumps(
            [{"fips": s, "name": state_name[s], "abbr": state_abbr[s]} for s in sorted(state_name)],
            indent=1,
        )
    )
    np.save(OUT / "population.npy", pop.astype(np.int32))
    (OUT / "contact_matrix.json").write_text(json.dumps(contact, indent=1))
    sp.save_npz(OUT / "commute.npz", commute, compressed=True)
    (OUT / "airports.json").write_text(json.dumps(air["airports"], indent=1))
    np.save(OUT / "air_od.npy", air["od"])
    sp.save_npz(OUT / "county_airport_weights.npz", air["weights"], compressed=True)

    counties["index"] = range(c)
    tol = 0.0
    while True:
        feats = geo_features(counties, "GEOID", ["index"], tol)
        size = write_geojson(OUT / "geometry" / "counties.geojson", feats)
        if size <= GEOJSON_MAX_BYTES:
            break
        tol = 0.5 if tol == 0 else tol * 2
        require(tol < 20, "cannot simplify county geometry under the size limit")
    states_gdf["name"] = states_gdf["NAME"]
    sfeats = geo_features(states_gdf, "STATEFP", ["name", "STUSPS"], tol)
    ssize = write_geojson(OUT / "geometry" / "states.geojson", sfeats)

    files_meta = manifest.get("files", {})
    by_key: dict[str, list] = {}
    for name, meta in sorted(files_meta.items()):
        by_key.setdefault(meta["key"], []).append({"file": name, **meta})
    sources_meta = {}
    for key, src in cfg["sources"].items():
        entries = by_key.get(key, [])
        sources_meta[key] = {
            "url": src.get("url") or src.get("url_template"),
            "vintage": src.get("vintage"),
            "files": [
                {k: e[k] for k in ("file", "sha256", "retrieved_at") if k in e} for e in entries
            ],
            "used": bool(entries),
        }

    bundle = {
        "version": BUNDLE_VERSION,
        "built_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "geography_vintage": "2020 county definitions (Connecticut: 8 counties)",
        "county_count": c,
        "state_count": len(states_gdf),
        "population_total": int(pop.sum()),
        "age_groups": AGE_GROUPS,
        "projection": "EPSG:5070 (CONUS Albers equal-area), kilometers",
        "air_travel_method": air["meta"]["method"],
        "air": air["meta"],
        "commute": {**commute_stats, "max_out_commuter_fraction_of_pop": max_out_frac},
        "geometry": {
            "simplify_tolerance_km": tol,
            "counties_geojson_bytes": size,
            "states_geojson_bytes": ssize,
        },
        "sources": sources_meta,
        "notes": [
            "Processed bundle for a toy model; values are illustrative inputs, not calibrated.",
            "Population: Census Vintage 2020 July 1, 2020 estimates aggregated to 5 age groups.",
            "Commuting flows to workplaces outside the continental US are dropped.",
        ],
    }
    (OUT / "bundle.json").write_text(json.dumps(bundle, indent=2))

    print(f"done: {c} counties, population {pop.sum():,}, air method {air['meta']['method']}")
    print(f"      counties.geojson {size / 1e6:.2f} MB (simplify tolerance {tol} km)")
    print(f"      max out-commuting workers / population: {max_out_frac:.3f}")
    if math.isfinite(contact["raw_reciprocity_error"]):
        print(f"      Prem raw reciprocity error: {contact['raw_reciprocity_error']:.3f}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BuildError as e:
        print(f"BUILD FAILED: {e}", file=sys.stderr)
        sys.exit(1)
