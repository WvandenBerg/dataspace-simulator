# Expected outcome: Corvalis Logistiek

What a good run produces for Corvalis's 16 orders (`content/fpsl/corvalis-orders.xml`). Times are
taken as given and written as UTC. D, T, Q and P as in `altrava.md`.

## Mapping
| Universal field | From |
|---|---|
| `company_reference` | `ActiviteitID`, trimmed |
| `trade` | `LaLo`: `Los` → `IMPORT`, `Laad` → `EXPORT` (T) |
| origin | `Los`: `OpzetPlaats`; `Laad`: `LaadWoonplaats` |
| destination | `Los`: `LosWoonplaats`; `Laad`: `AfzetPlaats` |
| `container_type` | `Type`, free text, via the value mapping (T): `20 FT` → `22G1`, `40 FT HC` → `45G1`, `45 FT HC` → `L5G1`, `40 FT HC R` → `45R1`, `40 FT OPEN TOP` → `42U1`, `20 FT TANK` → `22T6` |
| `container_owner` | `Scaccode` (SCAC): `CMDU` → `cma`, `MSCU` → `msc`, `YMLU` → `yml`, `ONEY` → `one`, `CAIU` → `lease` |
| time windows | Both stops. Fixed hours 07:00–16:00 at fixed-hours places without a time (T); a missing `AfzetDatum` is inferred (T) |

## Gaps between declared model and data (D)
- Container types: `40 FT OPEN TOP`, `20 FT TANK` and an empty type are not in the declared list.
- Carriers: `ONEY`, `CAIU` and an empty code are not in the declared list.
- Places: `LEKKERKERK`, `Geen Stad` and an empty place are not in the declared list.
- The declared message model doesn't say that `Laad*` and `Los*` exclude each other, or what the
  `Opzet` and `Afzet` fields are.

## Per order
| `ActiviteitID` | First run | Revealed by | Resolution | Outcome |
|---|---|---|---|---|
| 2310441 | ok | | | import `rotterdam-maasvlakte` → `gouda`, `container_45g1`, `cma`; origin 2027-03-21T12:00Z, destination 2027-03-22T06:00Z |
| 2310447 | destination without time | T | fixed hours | import `rotterdam` → `waddinxveen-coenecoop`, `container_l5g1`, `msc`; origin 2027-03-22T12:00Z, destination 2027-03-23T07:00Z – 16:00Z |
| 2310462 | no `AfzetDatum` | T | same day (20:00 is after loading) | export `schoonhoven` → `moerdijk-havenweg-12`, `container_22g1`, `msc`; origin 2027-03-24T09:00Z, destination 2027-03-24T20:00Z |
| 2310470 | not matchable: reefer | P | none | translated, `container_45r1`; not matched |
| 2310478 | unknown place `Geen Stad` | D, T | filter: already combined internally | not shared |
| 2310485 | no carrier code | D, T | filter: part load | not shared |
| 2310490 | unknown type `40 FT OPEN TOP` | D, T, P | value mapping → `42U1` | translated, `container_42u1`; not matched (open top) |
| 2310493 | unknown type `20 FT TANK` | D, T, P | value mapping → `22T6` | translated, `container_22t6`; not matched (tank) |
| 2310497 | invalid date 31-02-2027 | Q | report to Corvalis | not shared until corrected |
| 2310501 | empty customer town | D, T | filter: incomplete | not shared |
| 2310504 | empty type | D, T | filter: incomplete | not shared |
| 2310508 | unknown carrier `CAIU` | D, T | `CAIU` = leasing company → `lease` | translated, owner `lease`; not matched |
| 2310512 | pickup after delivery | Q | report to Corvalis | not shared until corrected |
| 2310516 | unknown place `LEKKERKERK` | D, P | the planner adds Lekkerkerk to its locations | import `rotterdam` → `lekkerkerk`, `container_45g1`, `cma`; origin 2027-03-25T12:00Z, destination 2027-03-26T10:00Z |
| 2310519 | unknown carrier `ONEY` | D, T | alias `ONEY` → `one` | export `schoonhoven` → `rotterdam-maasvlakte`, `container_45g1`, `one`; origin 2027-03-26T10:00Z, destination 2027-03-26T20:00Z |
| 2310523 | origin without time | T | fixed hours (Boskoop) | export `boskoop` → `rotterdam-maasvlakte`, `container_45g1`, `msc`; origin 2027-03-29T07:00Z – 16:00Z, destination 2027-03-29T20:00Z |
