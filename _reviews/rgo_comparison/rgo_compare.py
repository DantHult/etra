#!/usr/bin/env python3
"""
RGO comparison: one region of the Etra mod against one region of vanilla EU5.

Reads the game's own script files (no hand counting) and writes:
    <mod_region>_locations.csv       one row per location in the mod region
    <vanilla_region>_locations.csv   one row per location in the vanilla region
    goods_summary.csv                each good's count / share / value, side by side
    area_breakdown.csv               goods per area, both regions
    problems.csv                     data problems found while parsing
    log_issues.csv                   game-log lines that name a mod-region location (if logs exist)
    rgo_tables.md                    every computed table, in markdown, for the report
    summary.json                     headline numbers

Defaults compare adnkhala_region (mod) with crescent_region (vanilla), 1337 start.

    python rgo_compare.py
    python rgo_compare.py --mod-region astanu_region --vanilla-region persia_region
    python rgo_compare.py --vanilla "D:/Steam/.../game" --no-logs

Load order rules used (mirrors how the game builds its database):
  * a mod file with the same relative path as a vanilla file replaces it;
  * folders listed in the mod's replace_paths drop all vanilla files;
  * goods definitions honour REPLACE:/TRY_REPLACE:/INJECT:/TRY_INJECT: prefixes.
"""

import argparse
import csv
import json
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

# --------------------------------------------------------------------------------------
# Paradox script parser
# --------------------------------------------------------------------------------------

TOKEN_RE = re.compile(
    r"""
    (?P<ws>\s+)
  | (?P<comment>\#[^\n]*)
  | (?P<str>"(?:[^"\\\n]|\\.)*")
  | (?P<op><=|>=|!=|\?=|==|=|<|>)
  | (?P<lb>\{)
  | (?P<rb>\})
  | (?P<word>[^\s{}=<>!?"\#]+)
  | (?P<other>.)
    """,
    re.X,
)
COLOR_TAGS = {"rgb", "hsv", "hsv360", "hex"}


class Block(list):
    """A parsed { } block: a list of (key, op, value). Bare values have key None."""

    def get(self, key, default=None):
        for k, _op, v in self:
            if k == key:
                return v
        return default

    def get_all(self, key):
        return [v for k, _op, v in self if k == key]

    def bare(self):
        return [v for k, _op, v in self if k is None and isinstance(v, str)]

    def pairs(self):
        return [(k, op, v) for k, op, v in self if k is not None]


def read_text(path):
    data = Path(path).read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    return data.decode("utf-8", errors="replace")


def tokenize(text):
    out = []
    for m in TOKEN_RE.finditer(text):
        kind = m.lastgroup
        if kind in ("ws", "comment"):
            continue
        val = m.group()
        if kind == "str":
            val = val[1:-1]
        out.append((kind, val))
    return out


def parse_text(text, warnings=None, source=""):
    toks = tokenize(text)
    n = len(toks)
    pos = 0

    def parse_block(top):
        nonlocal pos
        block = Block()
        while pos < n:
            kind, val = toks[pos]
            if kind == "rb":
                pos += 1
                if top:
                    if warnings is not None:
                        warnings.append(f"{source}: stray closing brace (token {pos})")
                    continue
                return block
            if kind == "lb":
                pos += 1
                block.append((None, None, parse_block(False)))
                continue
            if kind == "op":  # dangling operator; skip
                pos += 1
                continue
            # word / str
            if pos + 1 < n and toks[pos + 1][0] == "op":
                key, op = val, toks[pos + 1][1]
                pos += 2
                if pos >= n:
                    block.append((key, op, ""))
                    break
                vkind, vval = toks[pos]
                if vkind == "lb":
                    pos += 1
                    block.append((key, op, parse_block(False)))
                elif vval in COLOR_TAGS and pos + 1 < n and toks[pos + 1][0] == "lb":
                    pos += 2
                    block.append((key, op, parse_block(False)))
                else:
                    pos += 1
                    block.append((key, op, vval))
            else:
                pos += 1
                block.append((None, None, val))
        if not top and warnings is not None:
            warnings.append(f"{source}: block not closed before end of file")
        return block

    return parse_block(True)


def parse_file(path, warnings=None):
    return parse_text(read_text(path), warnings, str(path))


def to_float(v, default=None):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


# --------------------------------------------------------------------------------------
# File resolution (vanilla + mod load order)
# --------------------------------------------------------------------------------------


class Sources:
    def __init__(self, vanilla_root, mod_root=None, replace_paths=(), dlc=True):
        self.vanilla = Path(vanilla_root)
        self.mod = Path(mod_root) if mod_root else None
        self.replace_paths = [p.strip("/").replace("\\", "/") for p in replace_paths]
        self.dlc_roots = sorted((self.vanilla / "dlc").glob("*")) if dlc and (self.vanilla / "dlc").is_dir() else []

    def _replaced(self, rel):
        # replace_paths are relative to a content root (in_game/, main_menu/, ...)
        parts = rel.split("/", 1)
        sub = parts[1] if len(parts) > 1 else rel
        return any(sub == p or sub.startswith(p + "/") for p in self.replace_paths)

    def files(self, rel, pattern="*.txt"):
        """Effective files in a folder, sorted by file name like the game loads them."""
        found = {}
        if not (self.mod and self._replaced(rel)):
            for root in [self.vanilla] + self.dlc_roots:
                d = root / rel
                if d.is_dir():
                    for f in d.glob(pattern):
                        found[f.name] = f
        if self.mod:
            d = self.mod / rel
            if d.is_dir():
                for f in d.glob(pattern):
                    found[f.name] = f
        return [found[k] for k in sorted(found)]

    def file(self, rel):
        """A single file: the mod copy wins if it exists."""
        if self.mod and (self.mod / rel).is_file():
            return self.mod / rel
        p = self.vanilla / rel
        return p if p.is_file() else None

    def origin(self, path):
        if path is None:
            return "missing"
        p = str(path)
        if self.mod and p.startswith(str(self.mod)):
            return "mod"
        return "vanilla"


# --------------------------------------------------------------------------------------
# Loaders
# --------------------------------------------------------------------------------------

WATER_TOPO = {"ocean", "deep_ocean", "coastal_ocean", "inland_sea", "narrows", "ocean_wasteland"}
LAKE_TOPO = {"lakes", "high_lakes", "salt_pans"}


def location_kind(tpl):
    topo = tpl.get("topography", "")
    if topo in WATER_TOPO:
        return "sea"
    if topo in LAKE_TOPO:
        return "lake"
    if topo.endswith("_wasteland"):
        return "wasteland"
    if not tpl:
        return "no_template"
    return "land"


def load_geography(path, problems, tag):
    """definitions.txt -> {location: {continent, sub_continent, region, area, province}}"""
    tree = parse_file(path)
    geo = {}
    seen_in = defaultdict(list)
    empty_provinces = []
    regions = defaultdict(lambda: {"areas": defaultdict(list)})
    levels = ["continent", "sub_continent", "region", "area", "province"]

    def walk(block, path_keys):
        locs_here = block.bare()
        if locs_here:
            if len(path_keys) != 5:
                problems.append((tag, "|".join(path_keys), "warning", "locations at unexpected hierarchy depth",
                                 f"{len(locs_here)} locations directly under {'/'.join(path_keys)}"))
            info = dict(zip(levels, path_keys))
            for loc in locs_here:
                seen_in[loc].append(info.get("province", "/".join(path_keys)))
                if loc not in geo:
                    geo[loc] = info
        for k, _op, v in block:
            if k is None or not isinstance(v, Block):
                continue
            if len(path_keys) == 4 and not v.bare() and not any(isinstance(x[2], Block) for x in v):
                empty_provinces.append(("/".join(path_keys + [k])))
            if len(path_keys) == 3:
                regions[path_keys[2]]["areas"][k]  # touch
            if len(path_keys) == 4:
                regions[path_keys[2]]["areas"][path_keys[3]].append(k)
            walk(v, path_keys + [k])

    walk(tree, [])
    dups = {loc: provs for loc, provs in seen_in.items() if len(provs) > 1}
    return geo, dups, empty_provinces


def load_templates(path):
    tree = parse_file(path)
    out = {}
    dups = Counter()
    for k, _op, v in tree:
        if k is None or not isinstance(v, Block):
            continue
        rec = {}
        for kk, _o, vv in v:
            if kk is None:
                continue
            rec[kk] = vv if isinstance(vv, str) else "{...}"
        if k in out:
            dups[k] += 1
        out[k] = rec
    return out, dups


def load_named_locations(src):
    """{location: rgb int} from named_locations (the colour each location has in locations.png)."""
    names = {}
    for f in src.files("in_game/map_data/named_locations"):
        for k, _op, v in parse_file(f):
            if k and isinstance(v, str):
                try:
                    names[k] = int(v.lower().replace("0x", ""), 16)
                except ValueError:
                    names[k] = None
    return names


def map_adjacency(png_path, colors, targets, rivers_path=None):
    """Pixel adjacency in locations.png for the target locations.

    Returns {location: {"pixels": n, "neighbors": set(locations), "river_pixels": n}};
    None if numpy/Pillow are missing. Only the bounding box around the targets is analysed.
    rivers.png is palette-indexed: indices 0-15 are river pixels, 254/255 are background.
    """
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        return None
    Image.MAX_IMAGE_PIXELS = None
    arr = np.asarray(Image.open(png_path).convert("RGB"))
    tcols = np.array(sorted({colors[t] for t in targets if colors.get(t) is not None}), dtype=np.uint32)
    if not len(tcols):
        return {}
    h, w, _ = arr.shape
    rows_hit, cols_hit = [], np.zeros(w, dtype=bool)
    step = 512
    for r0 in range(0, h, step):
        c = arr[r0:r0 + step].astype(np.uint32)
        packed = (c[..., 0] << 16) | (c[..., 1] << 8) | c[..., 2]
        m = np.isin(packed, tcols)
        if m.any():
            rr = np.where(m.any(axis=1))[0]
            rows_hit += [r0 + rr.min(), r0 + rr.max()]
            cols_hit |= m.any(axis=0)
    if not rows_hit:
        return {t: {"pixels": 0, "neighbors": set()} for t in targets}
    cc = np.where(cols_hit)[0]
    r_lo, r_hi = max(min(rows_hit) - 2, 0), min(max(rows_hit) + 3, h)
    c_lo, c_hi = max(cc.min() - 2, 0), min(cc.max() + 3, w)
    c = arr[r_lo:r_hi, c_lo:c_hi].astype(np.uint32)
    p = (c[..., 0] << 16) | (c[..., 1] << 8) | c[..., 2]
    by_color = defaultdict(list)
    for loc, col in colors.items():
        if col is not None:
            by_color[col].append(loc)
    nb_by_col = defaultdict(set)
    for a, b in ((p[:, :-1], p[:, 1:]), (p[:-1, :], p[1:, :])):
        d = a != b
        ab = np.unique((a[d].astype(np.uint64) << np.uint64(24)) | b[d].astype(np.uint64))
        for v in ab.tolist():
            x, y = v >> 24, v & 0xFFFFFF
            nb_by_col[x].add(y)
            nb_by_col[y].add(x)
    uniq, counts = np.unique(p, return_counts=True)
    pix = dict(zip(uniq.tolist(), counts.tolist()))
    river = {}
    if rivers_path and Path(rivers_path).is_file():
        rim = Image.open(rivers_path)
        if rim.mode == "P" and rim.size == (w, h):
            ra = np.asarray(rim)[r_lo:r_hi, c_lo:c_hi]
            rmask = ra <= 15
            ru, rc = np.unique(p[rmask], return_counts=True)
            river = dict(zip(ru.tolist(), rc.tolist()))
    out = {}
    for t in targets:
        col = colors.get(t)
        nbr = set()
        if col is not None:
            for y in nb_by_col.get(col, ()):
                nbr.update(l for l in by_color.get(y, []) if l != t)
        out[t] = {"pixels": pix.get(col, 0) if col is not None else 0, "neighbors": nbr,
                  "river_pixels": river.get(col, 0) if (river and col is not None) else (0 if river else None)}
    return out


def load_ports(path):
    ports = defaultdict(list)
    if not path:
        return ports
    for i, line in enumerate(read_text(path).splitlines()):
        parts = line.split(";")
        if i == 0 or len(parts) < 2 or not parts[0].strip():
            continue
        ports[parts[0].strip()].append(parts[1].strip())
    return ports


def setup_files(src, date, stem_regex):
    rx = re.compile(stem_regex)
    return [f for f in src.files(f"main_menu/setup/{date}") if rx.search(f.name)]


def load_pops(src, date):
    pops = defaultdict(lambda: defaultdict(float))
    cultures = defaultdict(Counter)
    religions = defaultdict(Counter)
    for f in setup_files(src, date, r"_pops"):
        tree = parse_file(f)
        for k, _op, v in tree:
            if k != "locations" or not isinstance(v, Block):
                continue
            for loc, _o, lb in v:
                if loc is None or not isinstance(lb, Block):
                    continue
                for dp in lb.get_all("define_pop"):
                    if not isinstance(dp, Block):
                        continue
                    size = to_float(dp.get("size"), 0.0)
                    ptype = dp.get("type", "unknown")
                    pops[loc][ptype] += size
                    cultures[loc][dp.get("culture", "?")] += size
                    religions[loc][dp.get("religion", "?")] += size
    return pops, cultures, religions


def load_ranks(src, date):
    ranks = {}
    for f in setup_files(src, date, r"cities_and_buildings"):
        for k, _op, v in parse_file(f):
            if k == "locations" and isinstance(v, Block):
                for loc, _o, b in v:
                    if isinstance(b, Block) and b.get("rank"):
                        ranks[loc] = b.get("rank")
    return ranks


def load_markets(src, date):
    centers = set()
    for f in setup_files(src, date, r"_markets"):
        def walk(b):
            for k, _o, v in b:
                if k == "add_market" and isinstance(v, str):
                    centers.add(v)
                elif isinstance(v, Block):
                    walk(v)
        walk(parse_file(f))
    return centers


def load_roads(src, date):
    """Returns ({location: n_roads}, format_seen). Handles both road formats."""
    roads = Counter()
    formats = Counter()
    for f in setup_files(src, date, r"_roads"):
        for k, _op, v in parse_file(f):
            if k != "road_network" or not isinstance(v, Block):
                continue
            for kk, _o, vv in v:
                if kk == "roads" and isinstance(vv, Block):
                    formats["roads = {{ from to type }}"] += 1
                    inner = [x[2] for x in vv if isinstance(x[2], Block)] or [vv]
                    for ib in inner:
                        a, b = ib.get("from"), ib.get("to")
                        if a and b:
                            roads[a] += 1
                            roads[b] += 1
                elif kk and isinstance(vv, str):
                    formats["a = b"] += 1
                    roads[kk] += 1
                    roads[vv] += 1
    return roads, formats


OWN_KEYS = {"own_control_core", "own_control_integrated", "own_control_conquered", "own_control_colony",
            "own_core", "own_integrated", "own_conquered", "own_colony"}
TAG_RE = re.compile(r"^(?!(?:AND|NOR|NOT|OR|NAND)$)[A-Z][A-Z0-9]{2,3}$")  # Etra tags can be 4 chars (A325)


def load_owners(src, date):
    owners = defaultdict(list)
    for f in setup_files(src, date, r"_countries"):
        def walk(b, tag=None):
            for k, _o, v in b:
                if not isinstance(v, Block):
                    continue
                if k and TAG_RE.match(k):
                    walk(v, k)
                elif k in OWN_KEYS and tag:
                    for loc in v.bare():
                        owners[loc].append(tag)
                else:
                    walk(v, tag)
        walk(parse_file(f))
    return owners


def load_development(src, date):
    conf = {}
    for f in setup_files(src, date, r"_development"):
        for k, _op, v in parse_file(f):
            if k == "development" and isinstance(v, Block):
                for kk, _o, vv in v.pairs():
                    fv = to_float(vv)
                    if fv is not None:
                        conf[kk] = fv
    return conf


# --------------------------------------------------------------------------------------
# Goods
# --------------------------------------------------------------------------------------

PREFIX_RE = re.compile(r"^(REPLACE|TRY_REPLACE|INJECT|TRY_INJECT|REPLACE_OR_CREATE|INJECT_OR_CREATE):(.+)$")
UPPER = {"nobles", "clergy", "burghers", "upper"}


def load_goods(src, problems, tag):
    goods = {}
    origin = {}
    for f in src.files("in_game/common/goods"):
        tree = parse_file(f)
        for k, _op, v in tree:
            if k is None or not isinstance(v, Block):
                continue
            m = PREFIX_RE.match(k)
            mode, key = (m.group(1), m.group(2)) if m else ("", k)
            where = f"{src.origin(f)}:{f.name}"
            if mode in ("REPLACE", "TRY_REPLACE", "REPLACE_OR_CREATE"):
                if mode == "TRY_REPLACE" and key not in goods:
                    continue
                goods[key] = Block(v)
                origin[key] = (origin.get(key, ("", ""))[0] or where, where + f" ({mode})")
            elif mode in ("INJECT", "TRY_INJECT", "INJECT_OR_CREATE"):
                if key not in goods:
                    if mode == "TRY_INJECT":
                        continue
                    goods[key] = Block()
                goods[key].extend(v)
                origin[key] = (origin.get(key, (where, ""))[0], where + f" ({mode})")
            else:
                if key in goods:
                    problems.append((tag, key, "warning", "duplicate goods definition",
                                     f"{key} defined again in {where}; first in {origin[key][0]}"))
                goods[key] = Block(v)
                origin[key] = (where, "")
    out = {}
    for key, b in goods.items():
        demand = b.get("demand_add")
        demand_by = {}
        if isinstance(demand, Block):
            for dk, _o, dv in demand.pairs():
                demand_by[dk] = to_float(dv, 0.0)
        mult = b.get("demand_multiply")
        mult_by = {}
        if isinstance(mult, Block):
            for dk, _o, dv in mult.pairs():
                mult_by[dk] = to_float(dv, 0.0)
        tags = b.get("custom_tags")
        first_file = origin[key][0].split(":", 1)[-1]
        out[key] = {
            "key": key,
            "file": first_file,
            "defined_in": origin[key][0],
            "modified_in": origin[key][1],
            "category": b.get("category", "raw_material"),
            "method": b.get("method", "farming"),
            "price": to_float(b.get("default_market_price"), 1.0),
            "food": to_float(b.get("food"), 0.0),
            "base_production": to_float(b.get("base_production"), 0.0),
            "transport_cost": to_float(b.get("transport_cost"), 1.0),
            "ai_rgo_size_importance": to_float(b.get("ai_rgo_size_importance"), 0.0),
            "block_rgo_upgrade": b.get("block_rgo_upgrade", "no"),
            "max_rgo_size": b.get("max_rgo_size", ""),
            "inflation": b.get("inflation", "no"),
            "is_slaves": b.get("is_slaves", "no"),
            "demand_add": demand_by,
            "demand_multiply": mult_by,
            "wealth_impact": isinstance(b.get("wealth_impact_threshold"), Block),
            "custom_tags": " ".join(tags.bare()) if isinstance(tags, Block) else "",
            "demand_only_in_region": b.get_all("demand_only_in_region"),
            "demand_only_in_sub_continent": b.get_all("demand_only_in_sub_continent"),
            "demand_only_in_continent": b.get_all("demand_only_in_continent"),
            "location_potential": b.get("location_potential"),
            "has_potential": isinstance(b.get("location_potential"), Block),
        }
    return out


GROUP_RULE = ("staple food = `food` >= 3 and pops of all/lower strata demand it; "
              "luxury = only upper strata (nobles/clergy/burghers/upper) have `demand_add` for it; "
              "material = everything else (mostly building inputs)")


def goods_group(g):
    """Coarse economic group built only from fields in the goods definition (see GROUP_RULE)."""
    if g["category"] != "raw_material":
        return "produced"
    demand = g["demand_add"]
    upper_only = bool(demand) and all(k in UPPER for k in demand)
    if g["food"] >= 3 and demand and not upper_only:
        return "staple_food"
    if upper_only:
        return "luxury"
    return "material"


# --------------------------------------------------------------------------------------
# location_potential evaluator (static triggers only, as the readme says)
# --------------------------------------------------------------------------------------


def eval_trigger(block, ctx, unknown):
    """AND over entries. Returns True/False, or None if an unknown trigger decided it."""
    results = []
    for k, op, v in block:
        if k is None:
            continue
        results.append(eval_one(k, op, v, ctx, unknown))
    return tri_and(results)


def trigger_kinds(k, v):
    """Which static fields a clause tests (for explaining a failure)."""
    if not isinstance(v, Block):
        return {k}
    out = set()
    for kk, _o, vv in v:
        if kk is not None:
            out |= trigger_kinds(kk, vv)
    return out


def fail_reasons(block, ctx):
    """Top-level clauses of a location_potential that evaluate to False, by field tested."""
    reasons = set()
    for k, op, v in block:
        if k is None:
            continue
        if eval_one(k, op, v, ctx, set()) is False:
            kinds = trigger_kinds(k, v) & {"vegetation", "topography", "climate", "region", "area", "is_area_sea", "is_coastal"}
            reasons |= kinds or {k}
    return "+".join(sorted(reasons))


def tri_and(rs):
    if any(r is False for r in rs):
        return False
    if any(r is None for r in rs):
        return None
    return True


def tri_or(rs):
    if any(r is True for r in rs):
        return True
    if any(r is None for r in rs):
        return None
    return False


def tri_not(r):
    return None if r is None else (not r)


def eval_one(k, op, v, ctx, unknown):
    if isinstance(v, Block):
        kids = [eval_one(kk, oo, vv, ctx, unknown) for kk, oo, vv in v if kk is not None]
        if k == "AND":
            return tri_and(kids)
        if k == "OR":
            return tri_or(kids)
        if k == "NOR":
            return tri_not(tri_or(kids))
        if k == "NAND":
            return tri_not(tri_and(kids))
        if k == "NOT":
            a, b = tri_not(tri_and(kids)), tri_not(tri_or(kids))
            return a if a == b else None
        if k == "area":  # scope change to the location's area
            return eval_trigger(v, {**ctx, "_scope": "area"}, unknown)
        unknown.add(k)
        return None
    neg = op == "!="
    val = v
    res = None
    if k in ("vegetation", "topography", "climate"):
        res = ctx.get(k) == val
    elif k in ("region", "area", "province", "sub_continent", "continent"):
        target = val.split(":", 1)[-1]
        res = ctx.get(k) == target
    elif k == "is_area_sea":
        res = ctx.get("area_is_sea") == (val == "yes")
    elif k == "is_coastal":
        res = ctx.get("coastal") == (val == "yes")
    elif k in ("always",):
        res = val == "yes"
    else:
        unknown.add(k)
        return None
    return (not res) if neg else res


# --------------------------------------------------------------------------------------
# Goods consumers
# --------------------------------------------------------------------------------------


def count_consumers(src, goods_keys):
    """How many production methods / demand sets use each good as an input."""
    use = defaultdict(lambda: Counter())
    produce = defaultdict(set)

    def scan_methods(block, label, ctx_name):
        for k, _o, v in block:
            if not isinstance(v, Block):
                continue
            inputs = [kk for kk, _oo, vv in v if kk in goods_keys and to_float(vv) is not None]
            prod = v.get("produced")
            if inputs or prod:
                for g in inputs:
                    use[g][label] += 1
                if isinstance(prod, str):
                    produce[prod].add(f"{ctx_name}.{k}")
            scan_methods(v, label, k)

    for f in src.files("in_game/common/production_methods"):
        scan_methods(parse_file(f), "production_methods", f.stem)
    for f in src.files("in_game/common/building_types"):
        tree = parse_file(f)
        for bk, _o, bv in tree:
            if not isinstance(bv, Block):
                continue
            upm = bv.get("unique_production_methods")
            if isinstance(upm, Block):
                scan_methods(upm, "building_methods", bk)
    for f in src.files("in_game/common/goods_demand"):
        for k, _o, v in parse_file(f):
            if isinstance(v, Block):
                for kk, _oo, vv in v:
                    if kk in goods_keys and to_float(vv) is not None:
                        use[kk]["goods_demand:" + f.stem] += 1
    return use, produce


# --------------------------------------------------------------------------------------
# Region assembly
# --------------------------------------------------------------------------------------

POP_TYPES = ["peasants", "laborers", "slaves", "tribesmen", "burghers", "nobles", "clergy", "soldiers"]


class World:
    """All data for one load order (vanilla only, or vanilla + mod)."""

    def __init__(self, tag, src, date):
        self.tag = tag
        self.src = src
        self.problems = []
        p = self.problems
        defs = src.file("in_game/map_data/definitions.txt")
        tpls = src.file("in_game/map_data/location_templates.txt")
        self.paths = {"definitions": defs, "templates": tpls}
        self.geo, self.geo_dups, self.empty_provinces = load_geography(defs, p, tag)
        self.templates, self.template_dups = load_templates(tpls)
        self.named = load_named_locations(src)
        self.png = src.file("in_game/map_data/locations.png")
        self.ports = load_ports(src.file("in_game/map_data/ports.csv"))
        self.pops, self.cultures, self.religions = load_pops(src, date)
        self.ranks = load_ranks(src, date)
        self.markets = load_markets(src, date)
        self.roads, self.road_formats = load_roads(src, date)
        self.owners = load_owners(src, date)
        self.dev_conf = load_development(src, date)
        self.goods = load_goods(src, p, tag)
        self.consumers, self.producers = count_consumers(src, set(self.goods))
        # which areas are sea areas (all locations water)
        area_locs = defaultdict(list)
        for loc, g in self.geo.items():
            area_locs[g.get("area")].append(loc)
        self.area_is_sea = {
            a: all(location_kind(self.templates.get(l, {})) in ("sea", "lake") for l in ls) for a, ls in area_locs.items()
        }

    def region_locations(self, region):
        return [loc for loc, g in self.geo.items() if g.get("region") == region]

    def dev_estimate(self, loc, tpl, g, coastal):
        c = self.dev_conf
        parts = c.get("base", 0.0)
        harbor = to_float(tpl.get("natural_harbor_suitability"), 0.0)
        if coastal:
            parts += c.get("coastal", 0.0) * harbor
        if self.roads.get(loc):
            parts += c.get("road", 0.0)
        rank = self.ranks.get(loc)
        if rank:
            parts += c.get(rank, 0.0)
        for key in (tpl.get("vegetation"), tpl.get("climate"), tpl.get("topography"),
                    g.get("region"), g.get("area"), g.get("province"), loc):
            if key:
                parts += c.get(key, 0.0)
        return parts

    def build_rows(self, region, log_coastal=frozenset(), use_map=True):
        rows = []
        unknown_triggers = set()
        locs = self.region_locations(region)
        adj = (map_adjacency(self.png, self.named, locs, self.src.file("in_game/map_data/rivers.png"))
               if (use_map and self.png) else None)
        self.map_used = adj is not None
        for loc in locs:
            g = self.geo[loc]
            tpl = self.templates.get(loc, {})
            kind = location_kind(tpl)
            rm = tpl.get("raw_material", "")
            good = self.goods.get(rm)
            pops = self.pops.get(loc, {})
            pop_total = sum(pops.values())
            coastal_tpl = "natural_harbor_suitability" in tpl
            nbrs = adj.get(loc, {}).get("neighbors", set()) if adj else set()
            nkinds = Counter(location_kind(self.templates.get(n, {})) for n in nbrs)
            if adj is not None:
                coastal = nkinds.get("sea", 0) > 0
            else:
                coastal = coastal_tpl or loc in self.ports or loc in log_coastal
            ctx = {
                "vegetation": tpl.get("vegetation"), "topography": tpl.get("topography"), "climate": tpl.get("climate"),
                "region": g.get("region"), "area": g.get("area"), "province": g.get("province"),
                "sub_continent": g.get("sub_continent"), "continent": g.get("continent"),
                "coastal": coastal, "area_is_sea": self.area_is_sea.get(g.get("area"), False),
            }
            lp = ""
            lp_why = ""
            if good and good["has_potential"]:
                r = eval_trigger(good["location_potential"], ctx, unknown_triggers)
                lp = {True: "pass", False: "FAIL", None: "unknown"}[r]
                if r is False:
                    lp_why = fail_reasons(good["location_potential"], ctx)
            elif good:
                lp = "no_rule"
            dev = self.dev_estimate(loc, tpl, g, coastal) if kind == "land" else ""
            levels = ""
            if kind == "land":
                lv = 2 + 0.1 * dev + 0.025 * pop_total
                if tpl.get("vegetation") == "farmland":
                    lv *= 1.10
                levels = round(max(lv, 0), 2)
            owner = self.owners.get(loc, [])
            culture = self.cultures.get(loc)
            religion = self.religions.get(loc)
            row = {
                "location": loc,
                "province": g.get("province", ""),
                "area": g.get("area", ""),
                "region": g.get("region", ""),
                "sub_continent": g.get("sub_continent", ""),
                "kind": kind,
                "raw_material": rm,
                "goods_valid": ("yes" if good else ("NO" if rm else "")),
                "goods_category": good["category"] if good else "",
                "goods_group": goods_group(good) if good else "",
                "method": good["method"] if good else "",
                "base_price": good["price"] if good else "",
                "food_value": good["food"] if good else "",
                "location_potential": lp,
                "potential_fail_on": lp_why,
                "topography": tpl.get("topography", ""),
                "vegetation": tpl.get("vegetation", ""),
                "climate": tpl.get("climate", ""),
                "coastal": "yes" if coastal else "no",
                "coastal_source": "map" if adj is not None else "templates/ports/log",
                "lakeside": ("yes" if nkinds.get("lake", 0) else "no") if adj is not None else "",
                "map_pixels": adj.get(loc, {}).get("pixels", "") if adj else "",
                "has_river": (("yes" if adj.get(loc, {}).get("river_pixels") else "no")
                              if adj and adj.get(loc, {}).get("river_pixels") is not None else ""),
                "land_neighbors": nkinds.get("land", 0) if adj is not None else "",
                "natural_harbor_suitability": tpl.get("natural_harbor_suitability", ""),
                "port_sea_zones": " ".join(self.ports.get(loc, [])),
                "template_modifier": tpl.get("modifier", ""),
                "rank": self.ranks.get(loc, "rural"),
                "market_center": "yes" if loc in self.markets else "",
                "roads": self.roads.get(loc, 0),
                "owner": "/".join(owner),
                "culture": culture.most_common(1)[0][0] if culture else tpl.get("culture", ""),
                "religion": religion.most_common(1)[0][0] if religion else tpl.get("religion", ""),
                "pop_total": round(pop_total, 3),
            }
            for pt in POP_TYPES:
                row["pop_" + pt] = round(pops.get(pt, 0.0), 3)
            row["pop_other"] = round(sum(v for k, v in pops.items() if k not in POP_TYPES), 3)
            row["dev_est_no_river"] = round(dev, 2) if dev != "" else ""
            row["est_max_rgo_levels"] = levels
            row["in_named_locations"] = "yes" if loc in self.named else "NO"
            row["has_template"] = "yes" if tpl else "NO"
            rows.append(row)
        return rows, unknown_triggers


def vanilla_patterns(world):
    """World-wide vanilla placement habits: for each good, share of its locations per terrain value."""
    pat = defaultdict(lambda: defaultdict(Counter))
    totals = Counter()
    for loc, tpl in world.templates.items():
        if location_kind(tpl) != "land" or tpl.get("raw_material") not in world.goods:
            continue
        g = tpl["raw_material"]
        totals[g] += 1
        for f in ("vegetation", "topography", "climate"):
            pat[g][f][tpl.get(f, "")] += 1
        pat[g]["coastal"]["yes" if "natural_harbor_suitability" in tpl else "no"] += 1
    return pat, totals


RARE = 0.02  # a terrain value that holds under 2% of a good's vanilla locations counts as "rare"


def annotate_fit(rows, pat, totals):
    for r in rows:
        g = r["raw_material"]
        rare = []
        for f in ("vegetation", "topography", "climate"):
            share = pat[g][f].get(r[f], 0) / totals[g] if totals.get(g) else ""
            r[f"vanilla_share_{f}"] = round(share, 3) if share != "" else ""
            if share != "" and share < RARE:
                rare.append(f"{f}={r[f]}")
        r["vanilla_rare_terrain"] = " ".join(rare)


def swap_candidates(rows, A, B, goods, pat, totals, world, over_pp=2.0, under_pp=-1.5):
    """Locations holding an over-represented good where an under-represented good would fit.

    'Fits' = passes that good's location_potential (or it has none) and no terrain value is rare
    for that good in vanilla world-wide. Over/under = share difference vs the vanilla region.
    """
    na, nb = max(A["rgo_locations"], 1), max(B["rgo_locations"], 1)
    diff = {g: 100 * (A["goods"].get(g, 0) / na - B["goods"].get(g, 0) / nb) for g in set(A["goods"]) | set(B["goods"])}
    over = {g for g, d in diff.items() if d >= over_pp}
    under = sorted((g for g, d in diff.items() if d <= under_pp and g in goods), key=lambda g: diff[g])
    out = []
    for r in rgo_rows(rows):
        if r["raw_material"] not in over:
            continue
        if r["raw_material"] == "fish" and r["coastal"] == "yes":
            continue  # coastal fish is the vanilla pattern; keep it
        off = []
        if r["vanilla_rare_terrain"]:
            off.append("rare in vanilla: " + r["vanilla_rare_terrain"])
        if r["location_potential"] == "FAIL" and r["potential_fail_on"] != "climate":
            off.append("fails location_potential on " + r["potential_fail_on"])
        if r["raw_material"] == "fish" and r["coastal"] != "yes" and r["lakeside"] != "yes" and r["has_river"] != "yes":
            off.append("fish with no sea, lake or river")
        ctx = {"vegetation": r["vegetation"], "topography": r["topography"], "climate": r["climate"],
               "region": r["region"], "area": r["area"], "province": r["province"], "sub_continent": r["sub_continent"],
               "coastal": r["coastal"] == "yes", "area_is_sea": False}
        for g in under:
            gd = goods[g]
            if gd["has_potential"] and eval_trigger(gd["location_potential"], ctx, set()) is not True:
                continue
            shares = [pat[g][f].get(r[f], 0) / totals[g] if totals.get(g) else 0 for f in ("vegetation", "topography", "climate")]
            if min(shares) < RARE:
                continue
            out.append({"location": r["location"], "area": r["area"], "current_good": r["raw_material"],
                        "current_price": r["base_price"], "candidate_good": g, "candidate_price": gd["price"],
                        "price_gain": round(gd["price"] - r["base_price"], 2),
                        "terrain": f"{r['topography']}/{r['vegetation']}/{r['climate']}",
                        "coastal": r["coastal"], "has_river": r["has_river"],
                        "candidate_vanilla_share_min": round(min(shares), 3),
                        "current_share_diff_pp": round(diff[r["raw_material"]], 1),
                        "candidate_share_diff_pp": round(diff[g], 1),
                        "current_off_pattern": "; ".join(off)})
    out.sort(key=lambda s: (s["candidate_share_diff_pp"], not s["current_off_pattern"], -s["price_gain"], s["location"]))
    return out


# --------------------------------------------------------------------------------------
# Problems
# --------------------------------------------------------------------------------------


def region_problems(world, region, rows):
    out = []
    tag = world.tag
    locs = {r["location"] for r in rows}
    for r in rows:
        loc = r["location"]
        if r["has_template"] == "NO":
            out.append((tag, loc, "error", "no entry in location_templates.txt", ""))
        if r["in_named_locations"] == "NO":
            out.append((tag, loc, "error", "not in named_locations (no colour on the map)", ""))
        if r["kind"] == "land" and not r["raw_material"]:
            out.append((tag, loc, "error", "land location with no raw_material", f"{r['topography']}/{r['vegetation']}"))
        if r["goods_valid"] == "NO":
            close = [g for g in world.goods if g.startswith(r["raw_material"][:4])][:5]
            out.append((tag, loc, "error", "raw_material is not a defined good", f"{r['raw_material']} (similar: {', '.join(close)})"))
        if r["location_potential"] == "FAIL":
            out.append((tag, loc, "warning", "raw_material fails its good's location_potential",
                        f"{r['raw_material']} on {r['topography']}/{r['vegetation']}/{r['climate']}"))
        if r["kind"] == "land" and r["pop_total"] > 0 and not r["owner"]:
            out.append((tag, loc, "info", "populated but unowned at start", f"pop {r['pop_total']}"))
        if r["kind"] in ("sea", "lake", "wasteland") and r["pop_total"] > 0:
            out.append((tag, loc, "warning", f"pops defined on a {r['kind']} location", f"pop {r['pop_total']}"))
        src_ = "on the map" if r["coastal_source"] == "map" else "per ports.csv or game log"
        if r["coastal"] == "yes" and r["kind"] == "land" and not r["natural_harbor_suitability"]:
            out.append((tag, loc, "warning", f"coastal ({src_}) but no natural_harbor_suitability", ""))
        if r["coastal_source"] == "map" and r["kind"] == "land":
            if r["coastal"] == "no" and r["natural_harbor_suitability"]:
                out.append((tag, loc, "warning", "natural_harbor_suitability set but not on the coast (map)",
                            f"harbor {r['natural_harbor_suitability']}"))
            if r["coastal"] == "yes" and not r["port_sea_zones"]:
                out.append((tag, loc, "info", "coastal on the map but no ports.csv entry", ""))
            if r["map_pixels"] == 0:
                out.append((tag, loc, "error", "colour not found in locations.png", ""))
        if len(world.owners.get(loc, [])) > 1:
            out.append((tag, loc, "warning", "owned by more than one country in setup", r["owner"]))
    for loc, provs in world.geo_dups.items():
        if loc in locs:
            out.append((tag, loc, "error", "listed in more than one province in definitions.txt", ", ".join(provs)))
    for loc, n in world.template_dups.items():
        if loc in locs:
            out.append((tag, loc, "warning", "defined more than once in location_templates.txt", f"{n + 1} times"))
    for prov in world.empty_provinces:
        parts = prov.split("/")
        if len(parts) >= 3 and parts[2] == region:
            out.append((tag, prov, "warning", "empty province in definitions.txt", ""))
    # province key names that point at another area
    seen_prov = set()
    for r in rows:
        prov, area = r["province"], r["area"]
        if prov in seen_prov:
            continue
        seen_prov.add(prov)
        m = re.match(r"(.+_area_\d+)_prov_\d+$", prov)
        if m and m.group(1) != area:
            out.append((tag, prov, "info", "province name does not match its area", f"{prov} sits in {area}"))
    return out


# --------------------------------------------------------------------------------------
# Logs
# --------------------------------------------------------------------------------------


def scan_logs(log_dir, locs, goods_keys):
    if not log_dir or not Path(log_dir).is_dir():
        return [], set()
    rx = re.compile(r"(?<![A-Za-z0-9_])(" + "|".join(sorted(map(re.escape, locs), key=len, reverse=True)) + r")(?![A-Za-z0-9_])")
    grx = re.compile(r"in goods (\w+)")
    seen = {}
    coastal = set()
    for f in sorted(Path(log_dir).glob("error*.log")):
        for line in f.read_bytes().decode("utf-8", errors="replace").splitlines():
            msg = re.sub(r"^\[\d\d:\d\d:\d\d\]", "", line).strip()
            hits = set(rx.findall(msg))
            gm = grx.search(msg)
            if gm and gm.group(1) in goods_keys:
                hits.add("goods:" + gm.group(1))
            for h in hits:
                key = (h, msg)
                if key not in seen:
                    seen[key] = f.name
                if "is coastal but" in msg and not h.startswith("goods:"):
                    coastal.add(h)
    rows = [{"subject": h, "message": m, "first_seen_in": fn} for (h, m), fn in sorted(seen.items())]
    return rows, coastal


# --------------------------------------------------------------------------------------
# Stats + tables
# --------------------------------------------------------------------------------------


def rgo_rows(rows):
    return [r for r in rows if r["kind"] == "land" and r["goods_valid"] == "yes"]


def fmt(x, nd=1):
    if isinstance(x, float):
        return f"{x:,.{nd}f}"
    return str(x)


def md_table(headers, data):
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    for row in data:
        lines.append("| " + " | ".join(fmt(c) if not isinstance(c, str) else c for c in row) + " |")
    return "\n".join(lines)


def region_stats(rows):
    land = [r for r in rows if r["kind"] == "land"]
    rgo = rgo_rows(rows)
    kinds = Counter(r["kind"] for r in rows)
    goods = Counter(r["raw_material"] for r in rgo)
    total = len(rgo)
    top3 = goods.most_common(3)
    hhi = sum((c / total) ** 2 for c in goods.values()) if total else 0
    pop = sum(r["pop_total"] for r in land)
    value = sum(r["base_price"] for r in rgo)
    cap_value = sum(r["base_price"] * (r["est_max_rgo_levels"] or 0) for r in rgo)
    groups = Counter(r["goods_group"] for r in rgo)
    methods = Counter(r["method"] for r in rgo)
    return {
        "locations_all": len(rows),
        "kinds": dict(kinds),
        "land": len(land),
        "rgo_locations": total,
        "provinces": len({r["province"] for r in land}),
        "areas": len({r["area"] for r in land}),
        "pop_total": pop,
        "pop_avg_per_land": pop / len(land) if land else 0,
        "pop_by_type": {pt: sum(r["pop_" + pt] for r in land) for pt in POP_TYPES},
        "distinct_goods": len(goods),
        "goods": goods,
        "top3_share": sum(c for _, c in top3) / total if total else 0,
        "hhi": hhi,
        "effective_goods": 1 / hhi if hhi else 0,
        "value_count_price": value,
        "value_per_location": value / total if total else 0,
        "capacity_value": cap_value,
        "groups": groups,
        "methods": methods,
        "dev_avg": sum(r["dev_est_no_river"] for r in land) / len(land) if land else 0,
        "levels_avg": sum(r["est_max_rgo_levels"] for r in land) / len(land) if land else 0,
        "coastal_land": sum(1 for r in land if r["coastal"] == "yes"),
        "owners": Counter(r["owner"] or "(none)" for r in land),
        "ranks": Counter(r["rank"] for r in land),
        "markets": sum(1 for r in land if r["market_center"]),
        "potential": Counter(r["location_potential"] for r in rgo),
    }


def terrain_crosstab(rows, field):
    tab = defaultdict(Counter)
    for r in rgo_rows(rows):
        tab[r[field]][r["raw_material"]] += 1
    return tab


def build_markdown(a_name, b_name, A, B, a_rows, b_rows, goods_a, goods_b, problems, log_rows, meta):
    out = []
    w = out.append
    w(f"# RGO tables: {a_name} (mod) vs {b_name} (vanilla)\n")
    w(f"Generated by `rgo_compare.py`. Start date {meta['date']}. Counts are RGO locations "
      "(land, not wasteland, with a valid raw_material) unless a table says otherwise.\n")

    w("## 1. Scale\n")
    w(md_table(["Metric", a_name, b_name], [
        ["Locations in region (all kinds)", A["locations_all"], B["locations_all"]],
        ["  land / sea / lake / wasteland / no template",
         "/".join(str(A["kinds"].get(k, 0)) for k in ("land", "sea", "lake", "wasteland", "no_template")),
         "/".join(str(B["kinds"].get(k, 0)) for k in ("land", "sea", "lake", "wasteland", "no_template"))],
        ["RGO locations", A["rgo_locations"], B["rgo_locations"]],
        ["Land provinces", A["provinces"], B["provinces"]],
        ["Land areas", A["areas"], B["areas"]],
        ["Total pop (setup units, 1 = 1,000)", A["pop_total"], B["pop_total"]],
        ["Average pop per land location", A["pop_avg_per_land"], B["pop_avg_per_land"]],
        ["  peasants", A["pop_by_type"]["peasants"], B["pop_by_type"]["peasants"]],
        ["  slaves", A["pop_by_type"]["slaves"], B["pop_by_type"]["slaves"]],
        ["  tribesmen", A["pop_by_type"]["tribesmen"], B["pop_by_type"]["tribesmen"]],
        ["  burghers", A["pop_by_type"]["burghers"], B["pop_by_type"]["burghers"]],
        ["  nobles + clergy", A["pop_by_type"]["nobles"] + A["pop_by_type"]["clergy"],
         B["pop_by_type"]["nobles"] + B["pop_by_type"]["clergy"]],
        ["  laborers", A["pop_by_type"]["laborers"], B["pop_by_type"]["laborers"]],
        ["Average development estimate (no rivers)", A["dev_avg"], B["dev_avg"]],
        ["Average est. max RGO levels", A["levels_avg"], B["levels_avg"]],
        ["Coastal land locations", A["coastal_land"], B["coastal_land"]],
        ["Towns / cities / other ranks", ", ".join(f"{k} {v}" for k, v in A["ranks"].most_common()),
         ", ".join(f"{k} {v}" for k, v in B["ranks"].most_common())],
        ["Market centres", A["markets"], B["markets"]],
    ]))
    w("")
    w("Owners at start (land locations):\n")
    w(md_table(["Region", "Owners"], [
        [a_name, ", ".join(f"{k} {v}" for k, v in A["owners"].most_common())],
        [b_name, ", ".join(f"{k} {v}" for k, v in B["owners"].most_common())],
    ]))
    w("")

    w("## 2. Goods mix\n")
    w(md_table(["Metric", a_name, b_name], [
        ["Distinct goods", A["distinct_goods"], B["distinct_goods"]],
        ["Top 3 goods share", f"{A['top3_share']:.1%}", f"{B['top3_share']:.1%}"],
        ["Herfindahl index (0-1, higher = more concentrated)", f"{A['hhi']:.3f}", f"{B['hhi']:.3f}"],
        ["Effective number of goods (1/HHI)", A["effective_goods"], B["effective_goods"]],
    ]))
    w("")
    w("Top 10 goods per region:\n")
    ta, tb = A["goods"].most_common(10), B["goods"].most_common(10)
    rows = []
    for i in range(max(len(ta), len(tb))):
        ra = ta[i] if i < len(ta) else ("", 0)
        rb = tb[i] if i < len(tb) else ("", 0)
        rows.append([str(i + 1), ra[0], f"{ra[1]} ({ra[1] / A['rgo_locations']:.0%})" if ra[0] else "",
                     rb[0], f"{rb[1]} ({rb[1] / B['rgo_locations']:.0%})" if rb[0] else ""])
    w(md_table(["#", a_name, "count", b_name, "count"], rows))
    w("")
    w(f"Goods group split ({GROUP_RULE}):\n")
    grp = sorted(set(A["groups"]) | set(B["groups"]))
    w(md_table(["Group", a_name, b_name], [
        [g, f"{A['groups'].get(g, 0)} ({A['groups'].get(g, 0) / A['rgo_locations']:.0%})",
         f"{B['groups'].get(g, 0)} ({B['groups'].get(g, 0) / B['rgo_locations']:.0%})"] for g in grp]))
    w("")
    w("Members of each group present in either region: " + "; ".join(
        f"{g}: " + ", ".join(sorted({r['raw_material'] for r in rgo_rows(a_rows) + rgo_rows(b_rows) if r['goods_group'] == g}))
        for g in grp) + "\n")
    fa = [r["food_value"] for r in rgo_rows(a_rows)]
    fb = [r["food_value"] for r in rgo_rows(b_rows)]
    w(md_table(["Food (the goods' own `food` field)", a_name, b_name], [
        ["RGO locations whose good has any food value", sum(1 for x in fa if x > 0), sum(1 for x in fb if x > 0)],
        ["Sum of food values (index, not a yield)", sum(fa), sum(fb)],
        ["Average food value per RGO location", sum(fa) / len(fa), sum(fb) / len(fb)],
    ]))
    w("")
    w("Gathering method split (`method` field):\n")
    mth = sorted(set(A["methods"]) | set(B["methods"]))
    w(md_table(["Method", a_name, b_name], [
        [m, f"{A['methods'].get(m, 0)} ({A['methods'].get(m, 0) / A['rgo_locations']:.0%})",
         f"{B['methods'].get(m, 0)} ({B['methods'].get(m, 0) / B['rgo_locations']:.0%})"] for m in mth]))
    w("")

    w("## 3. Value\n")
    w(md_table(["Metric", a_name, b_name], [
        ["Sum of default_market_price over RGO locations", A["value_count_price"], B["value_count_price"]],
        ["Average price per RGO location", f"{A['value_per_location']:.2f}", f"{B['value_per_location']:.2f}"],
        ["Capacity-weighted value (price x est. max RGO levels), sensitivity only", A["capacity_value"], B["capacity_value"]],
    ]))
    w("")
    w("Value by good (count x price), top 12 per region:\n")
    va = sorted(((g, c * goods_a[g]["price"]) for g, c in A["goods"].items()), key=lambda x: -x[1])[:12]
    vb = sorted(((g, c * goods_b[g]["price"]) for g, c in B["goods"].items()), key=lambda x: -x[1])[:12]
    rows = []
    for i in range(max(len(va), len(vb))):
        ra = va[i] if i < len(va) else ("", 0.0)
        rb = vb[i] if i < len(vb) else ("", 0.0)
        rows.append([ra[0], f"{ra[1]:.1f} ({ra[1] / A['value_count_price']:.0%})" if ra[0] else "",
                     rb[0], f"{rb[1]:.1f} ({rb[1] / B['value_count_price']:.0%})" if rb[0] else ""])
    w(md_table([a_name, "value", b_name, "value"], rows))
    w("")
    w("Price bands:\n")
    def band(p):
        return "<1" if p < 1 else ("1-2" if p < 2 else ("2-3" if p < 3 else ("3-4" if p < 4 else ">=4")))
    ba = Counter(band(r["base_price"]) for r in rgo_rows(a_rows))
    bb = Counter(band(r["base_price"]) for r in rgo_rows(b_rows))
    w(md_table(["Price", a_name, b_name], [[b, f"{ba.get(b, 0)} ({ba.get(b, 0) / A['rgo_locations']:.0%})",
                                           f"{bb.get(b, 0)} ({bb.get(b, 0) / B['rgo_locations']:.0%})"]
                                          for b in ("<1", "1-2", "2-3", "3-4", ">=4")]))
    w("")

    w("## 4. Geography fit\n")
    w("`location_potential` check (the game evaluates this at setup; FAIL means the good is not allowed there):\n")
    pk = sorted(set(A["potential"]) | set(B["potential"]))
    w(md_table(["Result", a_name, b_name], [[k, A["potential"].get(k, 0), B["potential"].get(k, 0)] for k in pk]))
    w("")
    fa = Counter(r["potential_fail_on"] for r in rgo_rows(a_rows) if r["location_potential"] == "FAIL")
    fb = Counter(r["potential_fail_on"] for r in rgo_rows(b_rows) if r["location_potential"] == "FAIL")
    w("Which clause fails (field tested by the failing top-level clause):\n")
    w(md_table(["Fails on", a_name, b_name], [[k, fa.get(k, 0), fb.get(k, 0)]
                                              for k in sorted(set(fa) | set(fb), key=lambda k: -(fa.get(k, 0) + fb.get(k, 0)))]))
    w("")
    sa = Counter(r["climate"] for r in rgo_rows(a_rows) if r["potential_fail_on"] == "climate")
    sb = Counter(r["climate"] for r in rgo_rows(b_rows) if r["potential_fail_on"] == "climate")
    w("Climate of the climate-only failures: "
      f"{a_name} " + ", ".join(f"{k} {v}" for k, v in sa.most_common()) + f"; {b_name} " + ", ".join(f"{k} {v}" for k, v in sb.most_common()) + "\n")
    ga = Counter((r["raw_material"], r["potential_fail_on"]) for r in rgo_rows(a_rows) if r["location_potential"] == "FAIL")
    gb = Counter((r["raw_material"], r["potential_fail_on"]) for r in rgo_rows(b_rows) if r["location_potential"] == "FAIL")
    w("Failures by good and clause:\n")
    keys = sorted(set(ga) | set(gb), key=lambda k: -(ga.get(k, 0) + gb.get(k, 0)))
    w(md_table(["Good", "Fails on", a_name, b_name], [[k[0], k[1], ga.get(k, 0), gb.get(k, 0)] for k in keys]))
    w("")
    for field in ("vegetation", "topography", "climate"):
        ca = Counter(r[field] for r in rgo_rows(a_rows))
        cb = Counter(r[field] for r in rgo_rows(b_rows))
        keys = sorted(set(ca) | set(cb), key=lambda k: -(ca.get(k, 0) + cb.get(k, 0)))
        w(f"Terrain mix: {field}\n")
        w(md_table([field, a_name, b_name], [[k, f"{ca.get(k, 0)} ({ca.get(k, 0) / A['rgo_locations']:.0%})",
                                             f"{cb.get(k, 0)} ({cb.get(k, 0) / B['rgo_locations']:.0%})"] for k in keys]))
        w("")
        ta_, tb_ = terrain_crosstab(a_rows, field), terrain_crosstab(b_rows, field)
        w(f"Top goods by {field}:\n")
        w(md_table([field, f"{a_name} top goods", f"{b_name} top goods"], [
            [k, ", ".join(f"{g} {c}" for g, c in ta_[k].most_common(4)) if k in ta_ else "",
             ", ".join(f"{g} {c}" for g, c in tb_[k].most_common(4)) if k in tb_ else ""] for k in keys]))
        w("")
    w("Terrain-linked rates: how often a good appears on the terrain it is tied to "
      "(rate = locations with the good on that terrain / locations with that terrain):\n")
    links = [
        ("lumber", "vegetation", {"woods", "forest", "jungle"}),
        ("olives", "climate", {"mediterranean"}),
        ("rice", "topography", {"wetlands"}),
        ("wool", "vegetation", {"sparse"}),
        ("millet", "vegetation", {"sparse", "desert"}),
        ("legumes", "vegetation", {"sparse", "desert"}),
        ("wheat", "vegetation", {"grasslands", "farmland"}),
        ("livestock", "vegetation", {"grasslands", "sparse", "desert"}),
        ("fish", "coastal", {"yes"}),
    ]
    tr = []
    for good, field, vals in links:
        cells = [good, f"{field} in {'/'.join(sorted(vals))}"]
        for rows_ in (a_rows, b_rows):
            rg = rgo_rows(rows_)
            base = [r for r in rg if r[field] in vals]
            hit = sum(1 for r in base if r["raw_material"] == good)
            tot = sum(1 for r in rg if r["raw_material"] == good)
            cells.append(f"{hit}/{len(base)} ({hit / len(base):.0%}); {hit}/{tot} of the good" if base else "-")
        tr.append(cells)
    w(md_table(["Good", "Terrain", a_name, b_name], tr))
    w("")
    w("Coast and lakes (coastal = touches a sea location in locations.png when the map was read):\n")
    tr = []
    for name, rows_ in ((a_name, a_rows), (b_name, b_rows)):
        rg = rgo_rows(rows_)
        co = [r for r in rg if r["coastal"] == "yes"]
        lk = [r for r in rg if r["coastal"] != "yes" and r["lakeside"] == "yes"]
        inland = [r for r in rg if r["coastal"] != "yes" and r["lakeside"] != "yes"]
        fish = [r for r in rg if r["raw_material"] == "fish"]
        riv = [r for r in rg if r["has_river"] == "yes"]
        tr.append([name, len(co), len(lk), len(inland), len(riv),
                   f"{sum(1 for r in co if r['raw_material'] == 'fish')} / {sum(1 for r in lk if r['raw_material'] == 'fish')} / {sum(1 for r in inland if r['raw_material'] == 'fish')}",
                   f"{sum(1 for r in inland if r['raw_material'] == 'fish' and r['has_river'] == 'yes')}",
                   ", ".join(f"{g} {n}" for g, n in Counter(r["raw_material"] for r in co).most_common(5))])
    w(md_table(["Region", "coastal", "lakeside only", "inland", "on a river", "fish coastal/lake/inland",
                "inland fish on a river", "top coastal goods"], tr))
    w("")
    for name, rows_ in ((a_name, a_rows), (b_name, b_rows)):
        riv = Counter(r["raw_material"] for r in rgo_rows(rows_) if r["has_river"] == "yes")
        if riv:
            w(f"- {name} river locations by good: " + ", ".join(f"{g} {n}" for g, n in riv.most_common(8)))
    w("")
    pat, pt = meta["pat"], meta["pat_totals"]
    if pt.get("fish"):
        w(f"World-wide vanilla: {pat['fish']['coastal']['yes']}/{pt['fish']} fish locations "
          f"({pat['fish']['coastal']['yes'] / pt['fish']:.0%}) have natural_harbor_suitability, i.e. sit on a coast.\n")
    w(f"Placements vanilla rarely uses: terrain values that hold under {RARE:.0%} of that good's locations "
      "across the whole vanilla map:\n")
    tr = []
    for name, rows_ in ((a_name, a_rows), (b_name, b_rows)):
        rg = rgo_rows(rows_)
        n = sum(1 for r in rg if r["vanilla_rare_terrain"])
        tr.append([name, f"{n} of {len(rg)} ({n / len(rg):.0%})"])
    w(md_table(["Region", "RGO locations with a rare placement"], tr))
    w("")
    ca = Counter((r["raw_material"], r["vanilla_rare_terrain"]) for r in rgo_rows(a_rows) if r["vanilla_rare_terrain"])
    cb = Counter((r["raw_material"], r["vanilla_rare_terrain"]) for r in rgo_rows(b_rows) if r["vanilla_rare_terrain"])
    keys = sorted(set(ca) | set(cb), key=lambda k: -(ca.get(k, 0) + cb.get(k, 0)))
    w(md_table(["Good", "Rare terrain", a_name, b_name, "vanilla world share"], [
        [k[0], k[1], ca.get(k, 0), cb.get(k, 0),
         ", ".join(f"{t.split('=')[0]} {pat[k[0]][t.split('=')[0]].get(t.split('=')[1], 0)}/{pt[k[0]]}" for t in k[1].split())]
        for k in keys]))
    w("")

    w("## 5. Distribution by area\n")
    for name, rows_ in ((a_name, a_rows), (b_name, b_rows)):
        w(f"### {name}\n")
        by_area = defaultdict(list)
        for r in rgo_rows(rows_):
            by_area[r["area"]].append(r)
        tr = []
        for area, rs in sorted(by_area.items()):
            c = Counter(r["raw_material"] for r in rs)
            top = c.most_common(1)[0]
            tr.append([area, len(rs), len(c), f"{top[0]} ({top[1] / len(rs):.0%})",
                       f"{sum(r['base_price'] for r in rs) / len(rs):.2f}",
                       f"{sum(r['pop_total'] for r in rs):.1f}",
                       ", ".join(f"{g} {n}" for g, n in c.most_common(6))])
        w(md_table(["Area", "RGO locs", "distinct", "largest good", "avg price", "pop", "top goods"], tr))
        w("")
        # goods confined to one area
        good_areas = defaultdict(Counter)
        for r in rgo_rows(rows_):
            good_areas[r["raw_material"]][r["area"]] += 1
        multi = [(g, c) for g, c in good_areas.items() if sum(c.values()) >= 3]
        clustered = [(g, c) for g, c in multi if c.most_common(1)[0][1] / sum(c.values()) >= 0.75]
        w(f"Goods with 3+ locations where 75%+ sit in a single area: "
          + (", ".join(f"{g} ({c.most_common(1)[0][1]}/{sum(c.values())} in {c.most_common(1)[0][0]})" for g, c in sorted(clustered)) or "none")
          + "\n")
        spread = [(g, len(c)) for g, c in multi]
        w("Goods spread over the most areas: " + ", ".join(f"{g} ({n} areas)" for g, n in sorted(spread, key=lambda x: -x[1])[:8]) + "\n")

    w("## 6. Goods present in one region but not the other\n")
    only_a = sorted(set(A["goods"]) - set(B["goods"]))
    only_b = sorted(set(B["goods"]) - set(A["goods"]))
    w(f"- Only in {a_name}: " + (", ".join(f"{g} ({A['goods'][g]})" for g in only_a) or "none"))
    w(f"- Only in {b_name}: " + (", ".join(f"{g} ({B['goods'][g]})" for g in only_b) or "none"))
    mod_only = sorted(g for g in A["goods"] if g not in goods_b)
    w(f"- Goods in {a_name} that vanilla does not define at all: " + (", ".join(mod_only) or "none"))
    changed = sorted(g for g in A["goods"] if goods_a[g]["modified_in"])
    w(f"- Goods in {a_name} whose definition the mod changes: " + (", ".join(f"{g} ({goods_a[g]['modified_in']})" for g in changed) or "none"))
    w("")

    sw = meta.get("swaps") or []
    if sw:
        w(f"### Swap candidates in {a_name}\n")
        w("Locations holding a good that is over-represented against the vanilla region (+2 pp or more) where a good "
          "that is under-represented (-1.5 pp or less) passes its location_potential and uses terrain vanilla itself uses "
          "for it. Full list in `swap_candidates.csv`.\n")
        by_c = defaultdict(list)
        for s in sw:
            by_c[s["candidate_good"]].append(s)
        w(md_table(["Candidate good", "price", "share gap (pp)", "fitting locations", "of which off-pattern now",
                    "first examples (current good, * = off-pattern now)"], [
            [g, f"{ss[0]['candidate_price']}", f"{ss[0]['candidate_share_diff_pp']}", str(len({s['location'] for s in ss})),
             str(sum(1 for s in ss if s["current_off_pattern"])),
             ", ".join(f"{s['location']} ({s['current_good']}{'*' if s['current_off_pattern'] else ''})" for s in ss[:6])]
            for g, ss in sorted(by_c.items(), key=lambda kv: kv[1][0]["candidate_share_diff_pp"])]))
        w("")

    w("## 7. Problems\n")
    pc = Counter((p[0], p[3]) for p in problems)
    w(md_table(["Data set", "Issue", "Count"], [[k[0], k[1], str(v)] for k, v in sorted(pc.items())]))
    w("")
    if log_rows:
        lc = Counter(re.sub(r"'[^']*'|\[[^\]]*\]|\d+", "_", r["message"])[:110] for r in log_rows)
        w(f"Game-log lines naming {a_name} locations or its goods ({len(log_rows)} unique lines):\n")
        w(md_table(["Message pattern", "Lines"], [[k.replace("|", "/"), str(v)] for k, v in lc.most_common(15)]))
        w("")
    w("## Format notes\n")
    for k, v in meta["formats"].items():
        w(f"- {k}: {v}")
    w("")
    return "\n".join(out)


# --------------------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------------------


def write_csv(path, rows, fields=None):
    if not rows:
        Path(path).write_text("", encoding="utf-8")
        return
    fields = fields or list(rows[0].keys())
    with open(path, "w", newline="", encoding="utf-8") as fh:
        wr = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        wr.writeheader()
        wr.writerows(rows)


def short(region):
    return region[:-7] if region.endswith("_region") else region


def main():
    here = Path(__file__).resolve().parent
    default_mod = here.parent.parent
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--vanilla", default=r"C:\Program Files (x86)\Steam\steamapps\common\Europa Universalis V\game")
    ap.add_argument("--mod", default=str(default_mod))
    ap.add_argument("--mod-region", default="adnkhala_region")
    ap.add_argument("--vanilla-region", default="crescent_region")
    ap.add_argument("--date", default="1337", help="start-date setup folder (default 1337)")
    ap.add_argument("--logs", default=str(Path.home() / "Documents/Paradox Interactive/Europa Universalis V/logs"))
    ap.add_argument("--no-logs", action="store_true")
    ap.add_argument("--no-map", action="store_true", help="skip reading locations.png (coast from templates instead)")
    ap.add_argument("--out", default=str(here))
    args = ap.parse_args()

    meta_path = Path(args.mod) / ".metadata/metadata.json"
    replace_paths = []
    if meta_path.is_file():
        replace_paths = json.loads(read_text(meta_path)).get("game_custom_data", {}).get("replace_paths", [])

    print("Loading vanilla ...", file=sys.stderr)
    V = World("vanilla", Sources(args.vanilla), args.date)
    print("Loading vanilla + mod ...", file=sys.stderr)
    M = World("mod", Sources(args.vanilla, args.mod, replace_paths), args.date)

    for w_, reg in ((M, args.mod_region), (V, args.vanilla_region)):
        if not w_.region_locations(reg):
            cands = sorted({g.get("region") for g in w_.geo.values() if g.get("region")})
            print(f"Region '{reg}' not found in {w_.tag} definitions. Regions: {', '.join(cands)}", file=sys.stderr)
            sys.exit(2)

    mod_locs = M.region_locations(args.mod_region)
    log_rows, log_coastal = ([], set()) if args.no_logs else scan_logs(args.logs, mod_locs, set(M.goods))

    print("Reading map adjacency ...", file=sys.stderr) if not args.no_map else None
    a_rows, a_unknown = M.build_rows(args.mod_region, frozenset(log_coastal), not args.no_map)
    b_rows, b_unknown = V.build_rows(args.vanilla_region, frozenset(), not args.no_map)
    pat, pat_totals = vanilla_patterns(V)
    annotate_fit(a_rows, pat, pat_totals)
    annotate_fit(b_rows, pat, pat_totals)

    problems = [p for p in M.problems if True] + [p for p in V.problems]
    problems += region_problems(M, args.mod_region, a_rows)
    problems += region_problems(V, args.vanilla_region, b_rows)
    for g in sorted(a_unknown | b_unknown):
        problems.append(("both", g, "info", "location_potential uses a trigger this script cannot evaluate", g))

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    a_name, b_name = short(args.mod_region), short(args.vanilla_region)
    write_csv(out / f"{a_name}_locations.csv", a_rows)
    write_csv(out / f"{b_name}_locations.csv", b_rows)

    A, B = region_stats(a_rows), region_stats(b_rows)
    # goods summary
    all_goods = sorted(set(A["goods"]) | set(B["goods"]),
                       key=lambda g: -(A["goods"].get(g, 0) / max(A["rgo_locations"], 1) + B["goods"].get(g, 0) / max(B["rgo_locations"], 1)))
    gs = []
    for g in all_goods:
        gd = M.goods.get(g) or V.goods.get(g)
        ca, cb = A["goods"].get(g, 0), B["goods"].get(g, 0)
        cons_m, cons_v = M.consumers.get(g, Counter()), V.consumers.get(g, Counter())
        pa = sum(r["pop_total"] for r in rgo_rows(a_rows) if r["raw_material"] == g)
        pb = sum(r["pop_total"] for r in rgo_rows(b_rows) if r["raw_material"] == g)
        gs.append({
            "good": g,
            "in_vanilla": "yes" if g in V.goods else "NO",
            "mod_changes_definition": M.goods[g]["modified_in"] if g in M.goods else "",
            "category": gd["category"], "group": goods_group(gd), "method": gd["method"],
            "base_price": gd["price"], "food": gd["food"], "base_production": gd["base_production"],
            "transport_cost": gd["transport_cost"],
            "max_rgo_size": gd["max_rgo_size"],
            "block_rgo_upgrade": gd["block_rgo_upgrade"] if gd["block_rgo_upgrade"] != "no" else "",
            "inflation": gd["inflation"] if gd["inflation"] != "no" else "",
            "has_location_potential": "yes" if gd["has_potential"] else "",
            "demand_add": " ".join(f"{k}={v}" for k, v in gd["demand_add"].items()),
            "demand_only_in": " ".join(gd["demand_only_in_sub_continent"] + gd["demand_only_in_region"] + gd["demand_only_in_continent"]),
            f"{a_name}_count": ca, f"{a_name}_share": round(ca / max(A["rgo_locations"], 1), 4),
            f"{b_name}_count": cb, f"{b_name}_share": round(cb / max(B["rgo_locations"], 1), 4),
            "share_diff_pp": round(100 * (ca / max(A["rgo_locations"], 1) - cb / max(B["rgo_locations"], 1)), 1),
            f"{a_name}_value": round(ca * gd["price"], 2), f"{b_name}_value": round(cb * gd["price"], 2),
            f"{a_name}_pop_on_good": round(pa, 2), f"{b_name}_pop_on_good": round(pb, 2),
            f"{a_name}_potential_fail": sum(1 for r in a_rows if r["raw_material"] == g and r["location_potential"] == "FAIL"),
            f"{b_name}_potential_fail": sum(1 for r in b_rows if r["raw_material"] == g and r["location_potential"] == "FAIL"),
            "consumers_mod_load": sum(cons_m.values()),
            "consumers_vanilla": sum(cons_v.values()),
            "consumer_detail_mod_load": " ".join(f"{k}:{v}" for k, v in sorted(cons_m.items())),
            "made_by_buildings_mod_load": len(M.producers.get(g, ())),
        })
    write_csv(out / "goods_summary.csv", gs)

    ab = []
    for name, rows_ in ((a_name, a_rows), (b_name, b_rows)):
        by = defaultdict(Counter)
        for r in rgo_rows(rows_):
            by[r["area"]][r["raw_material"]] += 1
        for area, c in sorted(by.items()):
            tot = sum(c.values())
            for g, n in c.most_common():
                ab.append({"region": name, "area": area, "good": g, "count": n, "share_in_area": round(n / tot, 3),
                           "area_rgo_locations": tot})
    write_csv(out / "area_breakdown.csv", ab)

    prow = [{"data_set": p[0], "subject": p[1], "severity": p[2], "issue": p[3], "detail": p[4]} for p in problems]
    write_csv(out / "problems.csv", prow, ["data_set", "subject", "severity", "issue", "detail"])
    write_csv(out / "log_issues.csv", log_rows, ["subject", "message", "first_seen_in"])
    swaps = swap_candidates(a_rows, A, B, M.goods, pat, pat_totals, M)
    write_csv(out / "swap_candidates.csv", swaps)

    formats = {
        "mod definitions.txt": f"{M.src.origin(M.paths['definitions'])} copy",
        "mod location_templates.txt": f"{M.src.origin(M.paths['templates'])} copy",
        "roads (mod load)": ", ".join(f"{k} x{v}" for k, v in M.road_formats.items()) or "none",
        "roads (vanilla)": ", ".join(f"{k} x{v}" for k, v in V.road_formats.items()) or "none",
        "template fields only vanilla uses": ", ".join(sorted(
            {k for t in V.templates.values() for k in t} - {k for t in M.templates.values() for k in t})) or "none",
        "climates in mod region not in vanilla region": ", ".join(sorted(
            {r['climate'] for r in a_rows} - {r['climate'] for r in b_rows})) or "none",
    }
    meta = {"date": args.date, "formats": formats, "pat": pat, "pat_totals": pat_totals, "swaps": swaps}
    md = build_markdown(a_name, b_name, A, B, a_rows, b_rows, M.goods, V.goods, problems, log_rows, meta)
    (out / "rgo_tables.md").write_text(md, encoding="utf-8")

    def jsonable(d):
        return {k: (dict(v) if isinstance(v, Counter) else v) for k, v in d.items()}
    summary = {"mod_region": args.mod_region, "vanilla_region": args.vanilla_region, "date": args.date,
               a_name: jsonable(A), b_name: jsonable(B), "formats": formats,
               "unknown_triggers": sorted(a_unknown | b_unknown)}
    (out / "summary.json").write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")
    print(f"Wrote outputs to {out}", file=sys.stderr)
    print(f"{a_name}: {A['rgo_locations']} RGO locations, {A['distinct_goods']} goods; "
          f"{b_name}: {B['rgo_locations']} RGO locations, {B['distinct_goods']} goods", file=sys.stderr)


if __name__ == "__main__":
    main()
