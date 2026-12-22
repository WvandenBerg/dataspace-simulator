# Expected outcome: Altrava Transport

What a good run produces for Altrava's 14 orders (`content/fpsl/altrava-orders.json`). Times are taken
as given and written as UTC (`08:00` → `08:00Z`), as FPSL's own mappings do.

**Revealed by:**
- **D:** a gap between Altrava's declared model (`declared/fpsl/altrava/`) and its data;
- **T:** only Altrava's expert knows it;
- **Q:** source data quality, which Altrava must fix;
- **P:** the planner's own rules or code lists.

## Mapping
| Universal field | From |
|---|---|
| `company_reference` | `#` |
| `trade` | `OpdrachtType` (only `IMPORT`, `EXPORT`) |
| origin | import: `Ophaal Naam`; export: `Los Plaats` |
| destination | import: `Los Plaats`; export: `Inlever Naam` |
| `container_type` | `container_` + `Type`, lower case |
| `container_owner` | `Rederij Code` via the carrier code list; if empty, `Rederij` (T) |
| time window at the customer stop | `TransportDatum` + `BeginTijd`–`EindTijd`; `EindTijd` `00:00` = single moment (T). The other stop: `null` |

## Gaps between declared model and data (D)
- Places: `CTN-ZUID`, `Duisberg`, `ONBEKEND` are not in the place list.
- Carriers: `ZIMU` and an empty code are not in the carrier list.
- `OpdrachtType` is declared as `IMPORT`/`EXPORT` only; the data also has `OVERVOL`.
- The declared message model lacks `BeginTijd` and `EindTijd`, although every order has them.

## Per order
| `#` | First run | Revealed by | Resolution | Outcome |
|---|---|---|---|---|
| 1 | ok | | | export `venlo` → `antwerp-k1700`, `container_22g1`, `msk` (`SEJJ`, T); origin 2027-03-22T08:00Z – 12:00Z |
| 2 | ok | | | import `euromax` → `duisburg`, `container_45g1`, `msc`; destination 2027-03-22T13:00Z (single) |
| 3 | ok | | `oocl` is OOCL, part of COSCO (T); see `planner.md` on `ool`/`cos` | export `tilburg` → `rwg`, `container_42g1`, `cos`; origin 2027-03-23T07:30Z – 10:00Z |
| 4 | not matchable: reefer | P | none | translated, `container_45r1`; not matched |
| 5 | not matchable: `TGHU` | T, P | `TGHU` = leasing company → `lease` | translated, owner `lease`; not matched |
| 6 | unknown place `CTN-ZUID` | D, T | alias `CTN-ZUID` → `rwg` | export `tilburg` → `rwg`, `container_45g1`, `msc`; origin 2027-03-23T09:00Z – 12:00Z |
| 7 | unknown place `Duisberg` | D, T | alias (typo) → `duisburg` | import `rwg` → `duisburg`, `container_45g1`, `msc`; destination 2027-03-23T10:00Z |
| 8 | unknown or empty carrier code | D, T | use `Rederij` when the code is empty | import `euromax` → `venlo`, `container_45g1`, `msc`; destination 2027-03-24T08:00Z – 11:00Z |
| 9 | unknown carrier `ZIMU` | D, T | alias `ZIMU` → `zim` | export `venlo` → `ect-delta`, `container_42g1`, `zim`; origin 2027-03-24T13:00Z – 16:00Z |
| 10 | invalid trade `OVERVOL` | D, T | filter: terminal-to-terminal move | not shared |
| 11 | window ends before it starts | Q | report to Altrava (an STH issue) | not shared until corrected |
| 12 | not matchable: tank | P | none | translated, `container_22t6`; not matched |
| 13 | unknown place `ONBEKEND` | D, T | filter: terminal not known yet | not shared yet |
| 14 | ok | | | import `rwg` → `tilburg`, `container_45g1`, `msc`; destination 2027-03-26T08:00Z – 10:00Z |
