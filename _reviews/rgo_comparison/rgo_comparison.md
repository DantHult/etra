# RGO comparison: Adnkhala (Etra) vs the Crescent (vanilla)

1337 start only. Game 1.4.9 (build 982a642184d), mod at `main` (c44d739). This is analysis only: no mod files were changed.

Every number here comes from `rgo_compare.py` in this folder. The full generated tables are in `rgo_tables.md`, and the per-location data is in `adnkhala_locations.csv` and `crescent_locations.csv`. To rerun it, or point it at other regions:

```powershell
python .\rgo_compare.py
python .\rgo_compare.py --mod-region astanu_region --vanilla-region persia_region
```

You left the "why I'm comparing" line blank, so the recommendations cover both aims: matching the Crescent's richness and keeping placements consistent with vanilla.

> **Update, same day: recommended fixes 1–6 have been applied.** The analysis below describes the mod *before* those fixes. The regenerated CSVs and `rgo_tables.md` describe it *after* them, and were run with `--no-logs` because the game logs predate the fixes. What changed:
> - `ports.csv`: removed the 7 rows that pointed from inland locations at sea zones they don't touch. Moved etra1846's port to etra_sea174, the zone it actually borders. Added ports for the 10 coastal locations that had none. Coordinates follow vanilla's convention: a sea-side border pixel near the middle of the shared coast, with y counted from the bottom of the image. All 37 Adnkhala ports now touch their sea zone, and etra_sea168, etra_sea190 and etra_sea202 each have one.
> - `location_templates.txt`: removed `natural_harbor_suitability` from the 6 inland locations. Added `natural_harbor_suitability = 0.00` (the value every other Adnkhala coast uses) to the 10 coastal ones. Changed etra2082 from `flatland_wasteland` to `flatland`.
> - `06_pops.txt` (1337): removed etra1872's pops.
> - `definitions.txt`: removed the 7 empty provinces. The names for prov_1/2/3 in `etra_area_l_english.yml` were kept, in case you fill those provinces later.
> - `99_etra_injects.txt`: commented out the empty `NOR` wrappers in cocoa and tobacco. The list of removed regions stays as comments.
>
> After the fixes, Adnkhala has 165 RGO locations (etra2082 now counts), a value of 290.0 (vs the Crescent's 307.0) and a capacity value of 1,144. Its 36 coastal land locations all have a port and a harbour value.
>
> Not touched:
> - etra2092 (outside Adnkhala) still has two port rows, and vanilla never gives a location more than one. That's the likely reason etra_sea203 was reported as unconnected.
> - Fix 7 (road format) still needs an in-game check.

## Regions and data sources

| | Mod | Vanilla |
|---|---|---|
| Region key | `adnkhala_region` | `crescent_region` |
| Hierarchy | asia > middle_east | asia > middle_east |
| Land areas | `adnkhala_area_1` to `_5` | `iraq_arabi_area`, `jazira_area`, `levant_area` |
| Sea areas | `nsari_sea_area`, `adnkhala_sea_area` | `levantine_sea_area` |

Each side had exactly one matching region key, so I didn't need to stop and ask.

Data the script reads:
- `in_game/map_data/`: `definitions.txt` (hierarchy), `location_templates.txt` (raw_material, topography, vegetation, climate, harbour), `named_locations` with `locations.png` (real map adjacency), `rivers.png`, `ports.csv`
- `main_menu/setup/1337/`: `03_markets`, `06_pops`, `07_cities_and_buildings`, `09_roads`, `10_countries`, `14_development`
- `in_game/common/`: `goods`, `building_types`, `production_methods`, `goods_demand`
- your `error*.log` files from today's sessions

For the mod side, the script follows the game's load order: a mod file overrides the vanilla file of the same name, `replace_paths` folders drop vanilla entirely, and `TRY_REPLACE:`/`INJECT:` prefixes are applied to goods.

## How RGO output works: what the vanilla files confirm

| Claim | Where | Status |
|---|---|---|
| Each location produces one raw good. The amount depends on how many RGO workers work it. | `game_concept_raw_materials_desc`; tooltip `RAW_MATERIAL_LOCATION_DETAILS_TT` ("produces … each month with [N] rgo_pops working with it") | Confirmed |
| RGO workers are laborers or slaves | `game_concept_rgo_pops_desc` | Confirmed |
| Each RGO level employs up to 1,000 workers. The max level depends on development, advances and more. | `game_concept_rgo_desc` | Confirmed |
| Max RGO size: +2 base, +0.1 per development point, +0.025 per unit of population, +1 from `rural_development_modifier`, +10% on farmland | `static_modifiers/location.txt`, `vegetation/00_default.txt` | Values confirmed. The population unit isn't stated. |
| Output multipliers come from `local_raw_material_output` (events and static modifiers only; terrain and climate add none) and from per-good historical modifiers such as `falun_base` (+400% copper) | `static_modifiers/` | Confirmed |
| Goods sell at the market price. `default_market_price` is the starting price. | goods readme, tooltip | Confirmed |
| **Output per worker for each good** | Not in script; the engine handles it. `base_production` is set on only 5 goods and documented only as "Defaults to 0". | **Not confirmed** |
| Starting RGO employment | Engine-side. Defines cap it at 33% of RGO capacity, using at most 10% of peasants (`RGO_LOAD_TIME_*`). | Partly |
| Laborers in setup | Neither region defines any. They appear through peasant promotion. | n/a |

**Decision:** I couldn't confirm the per-worker yield, and neither region starts with laborers, so **value is not weighted by population**. The main value measure is location count × `default_market_price`. As a sensitivity check only, I also give a capacity-weighted value: price × estimated max RGO levels, built from the confirmed coefficients above. That estimate leaves out rivers and advances, assumes one population unit = 1,000 pops, and ignores the dyes cap (`max_rgo_size = 0.5`).

## 1. Scale

| Metric | Adnkhala | Crescent |
|---|---|---|
| Locations in region (land / sea / lake / wasteland) | 204 (164 / 38 / 0 / 2) | 219 (175 / 31 / 5 / 8) |
| RGO locations (land with a valid good) | **164** | **174** |
| Land provinces / areas | 36 / 5 | 29 / 3 |
| Land locations per province | 4.6 | 6.0 |
| Total pop (1 = 1,000) | 3,451 | 3,739 |
| Average pop per land location | 21.0 | 21.4 |
| Peasants / slaves / tribesmen | 3,176 (92%) / **34 (1%)** / 132 | 2,214 (59%) / **1,241 (33%)** / 242 |
| Burghers / nobles + clergy | 65 / **43.8** | 39 / **3.1** |
| Development estimate, average (no rivers) | 14.1 | 14.6 |
| Estimated max RGO levels, average | 4.0 | 4.0 |
| Coastal land locations (from the map) | 35 (21%) | 17 (10%) |
| Locations on a river | 65 (40%) | 79 (45%) |
| Cities / towns / market centres | 6 / 4 / 2 | 11 / 3 / 2 |
| Owners at start | 5 (A413 72, A411 41, A325 27, A419 20, A410 4) | 27 (MAM 46, HLG 22, FDL 21, …) |

The two regions are the same size class, with nearly identical population per location, development and RGO capacity. Adnkhala is cut finer (more, smaller provinces and areas) and has twice the coastline. The real difference is who the people are. A third of the Crescent is slaves, who are RGO workers by definition. Adnkhala is almost all peasants, and has 14× the nobles and clergy.

## 2. Goods mix

| Metric | Adnkhala | Crescent |
|---|---|---|
| Distinct goods | 24 | 27 |
| Share of the top 3 goods | 32.3% | 29.3% |
| Herfindahl index / effective number of goods | 0.070 / 14.3 | 0.065 / 15.4 |

| # | Adnkhala | Crescent |
|---|---|---|
| 1 | livestock 19 (12%) | livestock 20 (11%) |
| 2 | lumber 18 (11%) | wheat 16 (9%) |
| 3 | wheat 16 (10%) | cotton 15 (9%) |
| 4 | olives 13 (8%) | wool 14 (8%) |
| 5 | wool 13 (8%) | fruit 14 (8%) |
| 6 | fruit 12 (7%) | legumes 14 (8%) |
| 7 | cotton 11 (7%) | millet 12 (7%) |
| 8 | fish 10 (6%) | lumber 9 (5%) |

Goods don't have a "luxury" category in EU5 (every raw good is `category = raw_material`), so the groups below are derived from each good's own fields:
- **staple food**: `food` ≥ 3, and all or lower strata demand it
- **luxury**: only upper strata have `demand_add` for it
- **material**: everything else

| Group | Adnkhala | Crescent |
|---|---|---|
| Staple food (fish, fruit, legumes, livestock, millet, olives, rice, wheat, wild_game) | 84 (51%) | 90 (52%) |
| Material (cotton, wool, lumber, iron, stone, clay, dyes, silk, wine, beeswax, …) | 68 (41%) | 67 (39%) |
| Luxury (sugar, horses, salt, silver, pearls, fur, saffron) | 12 (7%) | 17 (10%) |
| Mining / forestry / farming (`method`) | 7% / 11% / 74% | 3% / 5% / 83% |
| Sum of `food` values (index) | 579.5 | 612.0 |

Concentration is about the same in both. Adnkhala swaps the Crescent's dry-farming goods (millet −9, legumes −9, clay −6, beeswax −4) for lumber (+9), olives (+6), fish (+6) and rice (+4). It also has twice the share of mining and forestry.

## 3. Value

| Metric | Adnkhala | Crescent | Gap |
|---|---|---|---|
| Sum of `default_market_price` over RGO locations | 288.0 | 307.0 | −6.2% |
| Average price per RGO location | 1.76 | 1.76 | 0 |
| Capacity-weighted value (sensitivity only) | 1,135 | 1,246 | −8.9% |

The average location is worth exactly the same in both regions. The 6% gap is the 10 fewer locations, not poorer goods. Underneath, the value sits in different goods:

| Where Adnkhala loses value | Δ | Where it gains | Δ |
|---|---|---|---|
| cotton (11 vs 15) | −12 | lumber (18 vs 9) | +13.5 |
| sugar (4 vs 7) | −9 | olives, fish, wine, iron | +6 each |
| legumes, millet | −9 each | silver (1, price 6) | +6 |
| silk (1 vs 3), beeswax (1 vs 5) | −8 each | rice, dyes, pearls | +4 each |
| saffron (0 vs 1), salt (2 vs 3) | −5, −4 | stone (4 vs 1) | +3 |

Adnkhala has less of the high-value cash crops (cotton, sugar, silk, saffron) and more mid-value bulk goods (lumber, iron, wine) and cheap food.

## 4. Geography fit

**Vanilla's own `location_potential` rules.** The script tests every location the way the game evaluates the rule. The surprise is that vanilla breaks its own rules about as often as the mod:

| | Adnkhala | Crescent |
|---|---|---|
| pass / no rule / FAIL | 64 / 48 / **52** | 66 / 56 / **52** |
| fails on climate only | 31 (26 of them `hot_semi_arid`) | 18 (11 `hot_semi_arid`) |
| fails on vegetation or topography | **21** | **34** |

Most goods' climate lists don't include the newer `hot_semi_arid` and `cold_semi_arid` climates, and your logs show no errors for these failures. So climate-only failures are a vanilla quirk, not a mod mistake. On real terrain mismatches, Adnkhala (21) is cleaner than the Crescent (34). Fifteen of the Crescent's 34 are farming on `desert`, mostly along the Iraqi rivers.

**Terrain.** Adnkhala is greener and wetter:

| | Adnkhala | Crescent |
|---|---|---|
| Vegetation | grasslands 33%, woods 28%, sparse 24%, farmland 9%, forest 6%, desert 0% | sparse 44%, desert 22%, grasslands 13%, woods 13% |
| Topography | flatland 51%, hills 24%, wetlands 14% | flatland 61%, hills 20%, plateau 11%, wetlands 4% |
| Climate | hot_semi_arid 37%, mediterranean 28%, arid 17%, continental 17% | mediterranean 39%, arid 25%, hot_semi_arid 16% |

**Does the mod follow vanilla's patterns?** Mostly yes. Goods turn up on their linked terrain at similar rates:

| Good on its terrain | Adnkhala | Crescent |
|---|---|---|
| lumber on woods/forest | 15/56 (27%) | 9/29 (31%) |
| rice on wetlands | 5/23 (22%) | 1/7 (14%) |
| wool on sparse | 8/39 (21%) | 11/77 (14%) |
| wheat on grasslands/farmland | 13/69 (19%) | 4/30 (13%) |
| olives on mediterranean | 9/46 (20%) | 7/68 (10%) |
| millet / legumes on sparse/desert | 3% / 3% | 9% / 10% |
| **fish on the coast** | **3/35 (9%)** | **4/17 (24%)** |

The lumber surplus comes from Adnkhala having more woodland, and the millet and legume shortfall from it having no desert and less sparse land. Both are consistent with the terrain.

The exceptions:
- **Fish is the outlier.** Vanilla puts 85% of its 1,599 fish locations on a coast, and all 4 of the Crescent's are coastal. In Adnkhala, 7 of 10 fish locations touch no sea and no lake. Five of those sit on a river, which vanilla also does. **etra1813** (flatland/forest) and **etra2113** (plateau/sparse) have no water at all. Meanwhile 35 coastal locations hold only 3 fish and 0 salt.
- **Placements vanilla never uses anywhere on its map:**
  - lumber on grasslands: etra2128, etra1918 (0 of 2,522 vanilla lumber locations)
  - lumber on sparse: etra2125 (0 of 2,522)
  - olives in a continental climate: etra1868 (0 of 92)
  - wine in an arid climate: etra1894 (0 of 210)

  The three lumber cases also fail lumber's own `location_potential`, which requires woods, forest or jungle. Overall, 21 Adnkhala locations (13%) use a terrain value that holds under 2% of that good's vanilla locations, against 9 (5%) in the Crescent. The other 16 are lumber or fish in Mediterranean or `hot_semi_arid` climates, plus one pearls tile. Lumber in a Mediterranean climate is 1.7% of vanilla lumber and the Crescent does it 4 times, so treat those 16 as weak flags.
- **Coastal goods.** Adnkhala's coastal goods are wheat 6, livestock 4, fish 3, olives 3. The Crescent's are fish 4, wheat 3, silk 2, cotton 2.

## 5. Distribution by area

| Area | RGO locs | Goods | Largest good | Avg price | Pop | Main goods |
|---|---|---|---|---|---|---|
| adnkhala_area_1 | 31 | 13 | olives 16% | **1.45** | 662 | olives 5, livestock 5, wheat 4, fish 4, lumber 3 |
| adnkhala_area_2 | 43 | 16 | olives 14% | 1.87 | 1,115 | olives 6, lumber 5, wine 5, cotton 5, livestock 4 |
| adnkhala_area_3 | 16 | 10 | wool 25% | 1.84 | **196** | wool 4, livestock 3, wheat 2 |
| adnkhala_area_4 | 49 | 19 | lumber 14% | 1.79 | 1,180 | lumber 7, rice 6, wheat 5, fruit 4, cotton 4 |
| adnkhala_area_5 | 25 | 12 | livestock 16% | 1.82 | 298 | livestock 4, wool 4, lumber 3, stone 3 |
| iraq_arabi_area | 54 | 17 | livestock 13% | 1.61 | 829 | livestock 7, cotton 6, millet 6, wheat 6, wool 5 |
| jazira_area | 48 | 18 | livestock 17% | 1.73 | 876 | livestock 8, legumes 5, clay 4, wool 4 |
| levant_area | 72 | 19 | wheat 10% | 1.90 | 2,034 | wheat 7, fruit 7, cotton 6, livestock 5, olives 5 |

Both regions spread most goods across areas: no area's largest good tops 25%. The clustering that does exist follows the terrain:
- Adnkhala: all 6 rice locations are in area_4, the marshes and wetlands, and 3 of 4 stone are in area_5.
- Crescent: all fish and salt are in the Levant, its only Mediterranean coast.

Adnkhala's economic weight sits in areas 2 and 4 (66% of the pop). Areas 3 and 5 are thin and pastoral, much like the Crescent's Jazira. Area_1 has the cheapest mix in either region (average price 1.45).

## 6. Mod-only goods

**None.** All 24 goods in Adnkhala are vanilla goods, and the mod doesn't change any of their definitions. I checked the whole mod as well: no location anywhere uses an undefined `raw_material` key. The mod's only goods changes are `TRY_REPLACE` overrides of cocoa and tobacco, which appear in neither region.

Consumers in the mod's load order (production methods, building methods and `goods_demand` entries):
- **Every Adnkhala good has at least one consumer.** The counts match vanilla except:
  - livestock: 24 vs 15, from the Sarusthari dinosaur cavalry in `etra_army_demands.txt`
  - lumber, stone, salt, wine: +1 to +3 each, from mod buildings
- **Adnkhala's surplus goods are the least consumed.** Olives have 2 consumers, fish 4 and pearls 1 (pop demand and events only), while lumber has 318.
- **No Adnkhala good has region-locked demand** (`demand_only_in_*`).

Placement matters for camels, though, which are not in either region. Camel demand is limited to the `middle_east` sub-continent and a few others. Adnkhala sits in `asia > middle_east`, in the block of `definitions.txt` that is commented `#un-used here to stop errors`. That comment is now wrong, because the region is in use.

## 7. Problems

### Data errors in Adnkhala

All of these come from the script, and the first four also appear in your game logs.

**1. Ports and harbour values are one location inland from the redrawn coast.** Each inland location below has a port in `ports.csv` pointing at a sea zone it doesn't touch. Each one borders a real coastal location that has no port:

| Has the port now (inland) | Port points to | Coastal neighbour without a port |
|---|---|---|
| etra1842 | etra_sea101 | etra1914 |
| etra1844 | etra_sea202, etra_sea174 | etra1871 |
| etra1846 (coastal, but its port points at the wrong zone) | etra_sea190 | etra1914 (etra1846 itself touches etra_sea174) |
| etra1847 | etra_sea190 | etra1856 |
| etra1850 | etra_sea168 | etra1848, etra1857 |
| etra1926 | etra_sea180 | etra1881 |
| etra2097 | etra_sea190 | etra1856, etra1857, etra1874 |

**2. Harbour values are on the wrong locations.**
- 10 coastal locations have no `natural_harbor_suitability` and no port: etra1871, etra2100, etra2062, etra1858, etra1914, etra1856, etra1874, etra1857, etra1848, etra1881.
- 6 inland locations have one: etra1842, etra1844, etra1847, etra1850, etra2097, etra1926.

**3. The Nsari sea is cut off.** Sea zones etra_sea168, etra_sea190, etra_sea202 and etra_sea203 have no ports connected. The log says this "breaks any maritime and control propagation".

**4. Pops on wasteland.**
- etra1872 (`dune_wasteland`) has 9.5k pops. The log says it is not an ownable location.
- etra2082 (`flatland_wasteland`, in east_zamara) has 18.7k pops, a wine RGO, and A411 owns it. Vanilla has 201 `flatland_wasteland` locations and gives none of them a raw good. The script leaves etra2082 out of every count above.

**5. Two fish locations have no water at all:** etra1813 and etra2113.

**6. Seven empty provinces in `definitions.txt`:** adnkhala_area_3_prov_1, _2, _3, _5, _7, _9 and adnkhala_area_4_prov_1.

**7. Three province keys are named after another area:**
- `adnkhala_area_1_prov_7` is in area_2
- `adnkhala_area_5_prov_6` and `adnkhala_area_3_prov_8` are in area_4

This is cosmetic. Search every reference before renaming any of them.

**8. No problems found for** missing raw materials, invalid goods keys, duplicate locations in `definitions.txt` or `location_templates.txt`, or duplicate goods. (Vanilla's one land location without a raw good is tharthar.)

### Outdated or divergent formats

| Item | Mod | Vanilla 1.4.9 | Impact |
|---|---|---|---|
| `09_roads.txt` | `roads = {{ from = a to = b type = gravel_road }}` (809 entries) | `road_network = { a = b }` | No log errors, so it may still load, but I can't confirm that. If it doesn't, Adnkhala loses the +2 road development that my estimate includes for 52 locations. Check with the road map mode. |
| `goods/99_etra_injects.txt` | Copies of cocoa and tobacco with the region lists commented out, which leaves an empty `NOR = { }` | Same goods with the region lists | The game logs "Unexpected non-static trigger nor in goods cocoa/tobacco". Apart from that, the copies match current vanilla. |
| `location_templates.txt` | No `movement_assistance` | Used only on sea zones | Not relevant to RGOs |
| Goods climate lists | n/a | Predate `hot_semi_arid` and `cold_semi_arid` | A vanilla issue that causes no log errors. No action needed. |
| Pops, ranks, development, templates, climates | Same structure and keys as vanilla, including the newer climates | | Up to date |

Outside Adnkhala, the script also found `placeholder_ee_sea_prov` nested inside the province `placeholder_ee_prov_18` in the unused continent of `definitions.txt`.

## What the differences mean for gameplay

This section is interpretation built on the numbers above. Verify it in game.

- **Overall richness is comparable.** Adnkhala's raw-goods value is 6% below the Crescent's (9% on the capacity check), entirely from having fewer locations. It won't feel poor, but it will feel different: more of a builder's economy than a cash-crop one.
- **Construction and military are strong.** Twice the lumber, 4× the stone and more iron, and lumber is the most consumed good in the game (318 consumers). Expect cheap buildings, ships and armies, and lumber and iron exports.
- **Clay and sand are missing.** Clay has 27 consumers (bricks, pottery, building costs) and sand 37 (glass). Adnkhala has 0 of either, so these will be imports.
- **Cash crops are weaker.** Fewer cotton, sugar and silk locations means a smaller textile and luxury export base. Wool (13), fiber crops (4) and dyes (2) still keep a cloth chain viable.
- **Luxury demand will outrun supply.** Adnkhala has 14× the nobles and clergy and 1.7× the burghers, but only 12 luxury locations against 17. Expect higher local prices for sugar, salt, horses and wine, and net imports of them.
- **Workforce ramp-up is slower.** The Crescent starts with 1,241k slaves, who count as RGO workers. Adnkhala's workers must come from peasants promoting to laborers. Its RGOs will probably fill more slowly after the start. How much depends on the engine, so compare RGO workers in the location panel early in a game.
- **Food is fine, but it doesn't trade.** The food index is 95% of the Crescent's, carried by olives, fish and rice. Olives and fish have almost no industrial consumers, so their surplus mostly feeds pops and earns little in trade.
- **Maritime trade is broken today.** Until the ports are fixed, the Nsari sea has no working port connections. That likely blocks maritime trade and control through it, so Adnkhala's long coastline is economically dead.
- **Markets are simpler.** Five owners instead of 27 means each Adnkhala state controls a broad goods mix. There will be less of the Crescent's small-state trading.

## Recommended changes

Each item is marked **[Data]** (the numbers or logs show it directly) or **[Judgment]** (my call on balance or design).

**Fixes** (1–6 applied; see the update note at the top)
1. **[Data]** Move the 7 port entries in `ports.csv` from the inland locations to their coastal neighbours (table in section 7). Give each coastal location a port on the sea zone it actually touches.
2. **[Data]** Add `natural_harbor_suitability` to the 10 coastal locations, and remove it from the 6 inland ones. This clears the log errors and, together with fix 1, lets the Nsari sea connect. The misplaced values are all 0.00, so moving them changes no development. Any non-zero value you give a coastal location adds 5 × that value to its development (`coastal = 5` in `14_development.txt`).
3. **[Data]** etra1872: remove its pops, or change it to an ownable topography.
4. **[Data]** etra2082: if it's meant to be a real, owned wine location, change its topography from `flatland_wasteland` to `flatland`. Otherwise remove its pops, RGO and owner.
5. **[Data]** Remove the empty `NOR = { }` blocks from cocoa and tobacco in `99_etra_injects.txt`.
6. **[Data]** Delete the 7 empty provinces from `definitions.txt`.
7. **[Data]** Check `09_roads.txt` in game with the road map mode. If Adnkhala shows no roads, convert the file to vanilla's `a = b` format.

**Placement consistency**

8. **[Data]** Re-place the off-pattern RGOs:
   - fish with no water: etra1813, etra2113
   - lumber on grasslands or sparse: etra2128, etra1918, etra2125
   - olives in a continental climate: etra1868
   - wine in an arid climate: etra1894

   `swap_candidates.csv` lists goods that pass vanilla's rules on each of these tiles. Which one to choose is a **[Judgment]** call.
9. **[Judgment]** Put a few more fish or salt RGOs on the 35 coastal locations. Only 9% of them have fish, against 24% in the Crescent and 85% of vanilla's fish being coastal. Coastal olives and livestock are the obvious ones to swap.

**Balance, if you want Crescent-level richness**

10. **[Judgment, data-guided]** Convert 3–4 surplus olive or lumber tiles to cotton or sugar. `swap_candidates.csv` lists 12 cotton and 15 sugar tiles where vanilla's rules allow it, mostly Mediterranean flatland in area_1 and area_2, for example:
    - etra1819, etra1825, etra1831, etra1832 (olives)
    - etra1814, etra1835, etra1836, etra1839 (lumber)

    Each swap adds +1.5 to +2 in price per location. Four swaps close about a third of the 19-point value gap.
11. **[Judgment]** Add 1–2 clay RGOs. Clay is cheap, but buildings need it and Adnkhala has none. Area_1 has the cheapest mix and would gain variety.
12. **[Judgment]** Consider a vanilla-style historical modifier for a flagship RGO. Vanilla uses `modifier = <name>_base` in `location_templates.txt` with a `local_<good>_output_modifier` (e.g. `falun_base`), and Adnkhala has none. etra2107 (rice city, 152k pop, the region's largest) is the natural candidate.
13. **[Judgment]** Don't add slaves just to match the Crescent's workforce, since that's a lore question. Play-test first. If Adnkhala's RGOs fill noticeably slower, more peasants in areas 3 and 5 would help more than changing goods.
14. **[Judgment]** Fix the misleading `#un-used here to stop errors` comment above the asia block in `definitions.txt`. Adnkhala lives there and gets middle_east sub-continent effects such as camel demand.

## Files in this folder

| File | Contents |
|---|---|
| `rgo_compare.py` | The extractor. `--help` lists the options (`--mod-region`, `--vanilla-region`, `--date`, `--no-map`, `--no-logs`). |
| `adnkhala_locations.csv`, `crescent_locations.csv` | One row per location: hierarchy, good, price, group, terrain, coast/lake/river, harbour, port, rank, owner, pops by type, development estimate, estimated RGO levels, `location_potential` result and failing clause, vanilla placement shares |
| `goods_summary.csv` | Each good side by side: count, share, value, definition fields, consumer counts |
| `area_breakdown.csv` | Goods per area for both regions |
| `swap_candidates.csv` | Over-represented tiles where an under-represented good fits vanilla's rules |
| `problems.csv`, `log_issues.csv` | Every flagged issue, and the game-log lines that name Adnkhala locations |
| `rgo_tables.md`, `summary.json` | All generated tables and headline numbers |
