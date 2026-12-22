# Expected outcome: Brevando Containers

What a good run produces for Brevando's 13 orders (`content/fpsl/brevando-orders.json`). Times are
taken as given and written as UTC; only the 05:00–12:00 default is Dutch time, converted to UTC
(summer time from 28 March). D, T, Q and P as in `altrava.md`.

## Mapping
| Universal field | From |
|---|---|
| `company_reference` | `order id` (text, leading zeros), plus a line number when an order has several lines (T) |
| `trade` | `direction`, upper case |
| origin | import: `start port/terminal`; export: `load/unload city` |
| destination | import: `load/unload city`; export: `end port/terminal` |
| `container_type` | `container type`: old ISO codes to new (`4510` → `45G1`, `2210` → `22G1`), `40HQ` → `45G1` (T) |
| `container_owner` | `carrier`: Brevando's own abbreviations (`YML`, `COS`, `MSC`; `CHS` = lease) |
| time window at the customer stop | `booked date` + `booked time`: a single moment; an empty time gives 05:00–12:00 (T) |

## Gaps between declared model and data (D)
- `booked date` and `carrier` are declared as required strings, but are sometimes `null`.
- Container types: `40HQ` is not in the declared list. Carriers: `CHS` is not either.
- Places: `KEMPEN` and `Adres Volgt Later` are not in the place list.
- `order id` is not unique: one order can have several container lines.

## Per order
| `order id` | First run | Revealed by | Resolution | Outcome |
|---|---|---|---|---|
| 00418201 | ok | | | import `rwg` → `tilburg`, `container_45g1`, `yml`; destination 2027-03-22T09:00Z |
| 00418236 | no booked time | T | default window | import `ect-delta` → `waalwijk`, `container_45g1`, `cos`; destination 2027-03-26T04:00Z – 11:00Z |
| 00418240 | ok | | | export `oss` → `euromax`, `container_45g1`, `msc`; origin 2027-03-23T11:30Z |
| 00418257 | unknown place `Adres Volgt Later` | D, T | filter: address pending | not shared yet |
| 00418263 | empty booked time | T | default window (summer time) | export `waalwijk` → `ect-delta`, `container_22g1`, `cos`; origin 2027-03-29T03:00Z – 10:00Z |
| 00418271 | no booked date | D, T | filter: not planned yet | not shared yet |
| 00418274 | unknown type `40HQ` | D, T | alias `40HQ` → `45G1` | import `rwg` → `tilburg`, `container_45g1`, `yml`; destination 2027-03-23T08:30Z |
| 00418280 | no carrier | D, Q | report to Brevando | not matchable until filled in |
| 00418283 | unknown place `KEMPEN` | D, P | the planner adds Kempen (DE) to its locations | import `ect-delta` → `kempen`, `container_45g1`, `cos`; destination 2027-03-24T11:00Z |
| 00418290 (2×) | duplicate reference | D, T | number the lines: `00418290-1`, `00418290-2` | two imports `euromax` → `oss`, `container_22g1`, `msc`; destination 2027-03-25T09:00Z |
| 00418294 | unknown carrier `CHS` | D, T | `CHS` = leasing company → `lease` | translated, owner `lease`; not matched |
| 00418297 | ok | | | export `tilburg` → `rwg`, `container_45g1`, `yml`; origin 2027-03-26T10:00Z |
