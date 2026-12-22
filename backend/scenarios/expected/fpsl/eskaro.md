# Expected outcome: Eskaro Transport

What a good run produces for Eskaro's 15 orders (`content/fpsl/eskaro-orders.json`). Times are taken
as given and written as UTC; only the decoupling window is Dutch time, converted to UTC (summer time
from 28 March). D, T, Q and P as in `altrava.md`.

## Mapping
| Universal field | From |
|---|---|
| `company_reference` | `shipmentSeq`, as text |
| `trade` | `importExport`: `I` → `IMPORT`, `E` → `EXPORT` |
| origin | import: `collect address`; export: `cargopoint city` (not `collect address`, which is the empty leg) |
| destination | import: `cargopoint city`; export: `dropoff address` |
| `container_type` | `container_` + `isoContainerCode`, lower case |
| `container_owner` | `carrier`: `OOCL` → `cos` (T), `HAPAG` → `hlc`, `DOLE` → `dol` (not in the planner's list), `BOXLEASE` → `lease` |
| time window at the customer stop | `cargopoint date` + `cargopoint time` (single moment); decoupled imports: next day 00:00–12:00 (T) |

## Gaps between declared model and data (D)
- `carrier` is declared as a required string, but is `null` in two orders.
- Places: `VOLGT`, `UNKNOWN`, `OUDERKERK AAN DE`, `POLDERKOEL BOTLEK` and an empty town are not in
  the place list.
- Carriers: `BOXLEASE` is not in the declared list. Container types: `22T6` is not either.

## Per order
| `shipmentSeq` | First run | Revealed by | Resolution | Outcome |
|---|---|---|---|---|
| 51201 | ok | | | import `ect-delta` → `oosterhout`, `container_45g1`, `cos`; destination 2027-03-22T08:00Z |
| 51207 | decoupling not visible in the data | T | next-day window; trim the trailing space | import `euromax` → `hoevelaken`, `container_45g1`, `hlc`; destination 2027-03-27T23:00Z – 2027-03-28T10:00Z |
| 51212 | ok | | | export `nijmegen` → `apm2`, `container_22g1`, `cos`; origin 2027-03-23T10:30Z |
| 51218 | decoupled export | T | filter | not shared |
| 51223 | rejected by the matching app: carrier `dol` unknown | P | none needed: a reefer, out of scope anyway. The gap itself goes to the planner (see `planner.md`) | translated, `container_45r1`, `dol`; rejected (corrupted) |
| 51230 | decoupling not visible in the data | T | next-day window | import `ect-delta` → `woudenberg`, `container_45g1`, `cos`; destination 2027-03-24T23:00Z – 2027-03-25T11:00Z |
| 51234 | no carrier | D, T | shipping line not known yet | translated, owner `unknown`; not matched |
| 51236 | no carrier | D, T | as 51234 | translated, owner `unknown`; not matched |
| 51239 | empty customer town | D, Q | report to Eskaro | not shared until corrected |
| 51241 | unknown place `VOLGT` | D, T | filter: address follows | not shared yet |
| 51244 | `UNKNOWN` collect address | D, T | none: only the empty leg; a mapping that uses `collect address` for exports fails here | export `nijmegen` → `apm2`, `container_22g1`, `cos`; origin 2027-03-25T10:00Z |
| 51247 | unknown place `OUDERKERK AAN DE` | D, T, P | truncated name; the planner adds Ouderkerk aan den IJssel | import `euromax` → `ouderkerk-aan-den-ijssel`, `container_45g1`, `hlc`; destination 2027-03-25T13:00Z |
| 51250 | unknown place `POLDERKOEL BOTLEK` | D, T | alias (customer name) → `polderkoel-botlek` | import `ect-delta` → `polderkoel-botlek`, `container_45g1`, `cos`; destination 2027-03-26T09:00Z |
| 51253 | unknown carrier `BOXLEASE` | D, T | leasing company → `lease` | translated, owner `lease`; not matched |
| 51256 | unknown type `22T6` | D, P | none | translated, `container_22t6`; not matched |
