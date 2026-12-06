"""Run exports (spec 10): run JSON and long-format CSVs, streamed."""

from __future__ import annotations

import csv
import io
import json
from collections.abc import Iterator
from typing import Any

import numpy as np

from plague.engine.base import COUNTY_HISTORY_FIELDS, POINT_FIELDS, STATE_POINT_FIELDS

EXPORT_SCHEMA_VERSION = 1


def jsonable(value: Any) -> Any:
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, dict):
        return {k: jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [jsonable(v) for v in value]
    return value


def _rows_to_csv(rows: Iterator[list[Any]]) -> Iterator[str]:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    n = 0
    for row in rows:
        writer.writerow(row)
        n += 1
        if n % 2000 == 0:
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate()
    yield buf.getvalue()


def _fmt(v: float) -> str:
    return repr(round(float(v), 6)) if np.isfinite(v) else ""


def header_comment(run: dict) -> str:
    sc = run["scenario"]
    return (
        f"# plague export; scenario={json.dumps(sc.get('name', ''))}; "
        f"resolved_seed={run['resolved_seed']}; bundle_version={run['bundle_version']}; "
        f"seed_county={run['seed_county']['fips']}; toy model with illustrative parameters\n"
    )


def national_csv(run: dict, series: dict) -> Iterator[str]:
    yield header_comment(run)

    def rows():
        yield ["day", "date", *POINT_FIELDS]
        for i, day in enumerate(series["day"]):
            yield [int(day), series["date"][i], *(_fmt(series[f][i]) for f in POINT_FIELDS)]

    yield from _rows_to_csv(rows())


def states_csv(run: dict, engine, states: list) -> Iterator[str]:
    yield header_comment(run)

    def rows():
        yield ["day", "date", "state_fips", "state_abbr", *STATE_POINT_FIELDS]
        data = engine.state_hist.data  # (days, S, fields)
        dates = engine.national_series()["date"]
        for d in range(data.shape[0]):
            for s, st in enumerate(states):
                yield [d, dates[d], st.fips, st.abbr, *(_fmt(v) for v in data[d, s])]

    yield from _rows_to_csv(rows())


def counties_csv(run: dict, engine, counties: list) -> Iterator[str]:
    yield header_comment(run)

    def rows():
        yield ["day", "county_fips", *COUNTY_HISTORY_FIELDS]
        data = engine.county_hist.data  # (days, fields, C)
        fips = [c.fips for c in counties]
        for d in range(data.shape[0]):
            block = data[d].T  # (C, fields)
            for i, f in enumerate(fips):
                yield [d, f, *(_fmt(v) for v in block[i])]

    yield from _rows_to_csv(rows())


def run_json(run: dict, engine, states: list, counties: list, scope: str) -> Iterator[str]:
    """Run JSON export. ``scope=counties`` adds per-county history (large; streamed)."""
    head = {
        "schema_version": EXPORT_SCHEMA_VERSION,
        "bundle_version": run["bundle_version"],
        "scenario": run["scenario"],
        "resolved_seed": run["resolved_seed"],
        "seed_county": run["seed_county"],
        "intervention_log": run["intervention_log"],
        "rules": run.get("rules", []),
        "notes": "Toy model with illustrative parameters; not a forecast.",
    }
    text = json.dumps(head)
    yield text[:-1]  # leave the object open
    national = jsonable(engine.national_series())
    yield ', "series": {"national": ' + json.dumps(national)
    yield ', "states": {'
    for i, st in enumerate(states):
        sep = "" if i == 0 else ", "
        yield f'{sep}"{st.fips}": ' + json.dumps(jsonable(engine.state_series(st.fips)))
    yield "}"
    if scope == "counties":
        yield ', "counties": {"fields": ' + json.dumps(COUNTY_HISTORY_FIELDS) + ', "data": {'
        for i, c in enumerate(counties):
            sep = "" if i == 0 else ", "
            s = engine.county_series(c.index)
            cols = {f: np.round(s[f], 4).tolist() for f in COUNTY_HISTORY_FIELDS}
            yield f'{sep}"{c.fips}": ' + json.dumps(cols)
        yield "}}"
    yield "}}"
