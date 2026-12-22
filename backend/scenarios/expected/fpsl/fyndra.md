# Expected outcome: Fyndra Logistics

What a good run produces for Fyndra's 10 orders (`content/fpsl/fyndra-orders.json`). The platform's
times are already UTC. D, T, Q and P as in `altrava.md`.

## Mapping
| Universal field | From |
|---|---|
| `company_reference` | `tenantOrderId` (not the platform's `id`) (T) |
| `trade` | `orderType` |
| origin | `pickUpInformation.location`; if `UNKNOWN`, the customer stop's event (`STUFFING`) (T) |
| destination | `dropOffInformation.location` (not `dropOffLocation`) (T) |
| `container_type` | `container_` + `isoEquipmentCode`, lower case |
| `container_owner` | `carrierSmdgCode` (SMDG); missing = shipper-owned → `unknown` (T) |
| time windows | `pickUpInformation` and `dropOffInformation`. For exports, if pickup ends after drop-off starts, use the `STUFFING` event's requested time (T) |

## Gaps between declared model and data (D)
- Locations: `BEKRTDC` and `UNKNOWN` are not in the declared list.
- Container types: `22T6` is not in the declared list.
- `carrierSmdgCode` is missing on one order.
- The declared model can't say that `pickUpLocation`/`dropOffLocation` include the empty legs, or that
  the export pickup window means opening hours.

## Per order
| `tenantOrderId` | First run | Revealed by | Resolution | Outcome |
|---|---|---|---|---|
| 5108201 | ok | | | export `polderkoel-botlek` → `euromax`, `container_45g1`, `cma`; origin 2027-03-23T07:00Z – 19:00Z, destination 2027-03-23T19:30Z – 22:00Z |
| 5108202 | decoupled export | T | filter | not shared |
| 5108203 | ok | | | import `rwg` → `venlo-dc`, `container_45g1`, `msk`; origin 2027-03-25T04:00Z, destination 2027-03-25T08:00Z |
| 5108204 | ok (pre-processing applied decoupling) | T | | import `rwg` → `venlo-dc`, `container_45g1`, `cma`; destination 2027-03-26T23:00Z – 2027-03-27T11:00Z |
| 5108205 | unknown type `22T6` | D, P | none | translated, `container_22t6`; not matched |
| 5108206 | unknown place `UNKNOWN` | D, T | use the `STUFFING` event's location (`PKBOTT1`) | export `polderkoel-botlek` → `rwg`, `container_45g1`, `msk`; origin 2027-03-24T07:00Z – 19:00Z, destination 2027-03-24T19:30Z – 22:00Z |
| 5108207 | unknown place `BEKRTDC` | D, P | the planner adds the Kortrijk site to its locations | import `euromax` → `kortrijk-dc`, `container_45g1`, `cma`; destination 2027-03-24T09:00Z |
| 5108208 | no carrier code | D, T | shipper-owned → `unknown` | translated, owner `unknown`; not matched |
| 5108209 | pickup ends after drop-off starts | T | pickup = `STUFFING` requested time | export `polderkoel-botlek` → `euromax`, `container_45g1`, `cma`; origin 2027-03-25T09:00Z, destination 2027-03-25T12:00Z – 14:00Z |
| 5108210 | no drop-off time | D, T | filter: not planned yet | not shared yet |
