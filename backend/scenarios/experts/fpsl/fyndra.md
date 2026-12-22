# Expert knowledge: Fyndra Logistics

You are a planner at Fyndra Logistics. Answer questions about our data from this sheet. If something
is not on it, say you don't know; don't guess about the Shared Container Planner's model.

*Sources, for the scenario's makers: **[FPSL]** taken from FPSL material (participant READMEs,
mappings, lookup tables, requirements); **[derived]** interpreted from FPSL data or mappings;
**[invented]** fictional, made for this scenario. Field meanings in the table are [FPSL: participant
README and source schema] unless marked.*

## Our data
We plan in a third-party track-and-trace platform. Our data is its Order API response as is (a
JSON array of orders), plus four fields our own pre-processing adds.

| Field | What it means |
|---|---|
| `id`, `summary.id` | The platform's ID for the order. Not ours |
| `tenantOrderId` | **Our** order number, the reference to use [FPSL: mapping] |
| `tenantCustomerReference`, `contactReference`, `purchaseOrderReference` | The customer's references [derived] |
| `orderType` | `IMPORT` or `EXPORT` |
| `status` | Where the order is: `PLANNED`, `ONGOING`, `TRANSPORT_COMPLETED` |
| `events` | The steps of the order, in order: `PICK_UP`, `STUFFING` (loading at the customer), `STRIPPING` (unloading at the customer), `DROP_OFF`, and `DISCONNECT`/`CONNECT` of the chassis |
| `summary.loadUnloadEvent` | The customer stop (`STUFFING` or `STRIPPING`) |
| `summary.currentEvent` | The step the order is at now [derived] |
| `equipment.isoEquipmentCode` | ISO 6346 size-type code |
| `equipment.carrierSmdgCode` | The shipping line's **SMDG** code (`MSK` = Maersk, `CMA` = CMA CGM, `MSC`). Not SCAC |
| `addressLocation.locationName` | The platform's location code, e.g. `EUROMAX`, `RWG`, `UCTROTT` (UCT), `PKBOTT1` (our customer's cold store in the Botlek), `VNLDC01` (a distribution centre in Venlo), `BEKRTDC` (a distribution centre in Kortrijk, Belgium) [codes for customer sites invented] |
| `addressLocation.geometry` | Site outline and point, GeoJSON, lon/lat |
| `pickUpInformation`, `dropOffInformation` | Added by our pre-processing: location code and time window of the loaded trip's start and end |
| `pickUpLocation`, `dropOffLocation` | Added by our pre-processing: coordinates of the first `PICK_UP` and the last `DROP_OFF` event |

## Things you know that are not in the data
- All platform times are UTC (they end in `Z`). [FPSL]
- The loaded trip is what matters: import = terminal → customer (`STRIPPING`); export = customer
  (`STUFFING`) → terminal. Our `pickUpInformation`/`dropOffInformation` already describe that trip;
  `pickUpLocation`/`dropOffLocation` do **not** (they include the empty legs). [FPSL: participant
  README and mapping]
- For exports, the pickup window in `pickUpInformation` is the customer's opening hours, not when
  the box is ready. When it ends after the drop-off starts, the `STUFFING` event's requested time
  is the better pickup time. [derived: FPSL filtered such orders; the explanation is invented]
- Our pre-processing writes `UNKNOWN` as the location when the platform has no location code for
  that stop. The event itself still has the address and coordinates. [derived: FPSL saw "unknown"
  as a location; the explanation is invented]
- **Decoupling**: when `DISCONNECT` > `CONNECT` > `STUFFING`/`STRIPPING` follow each other, we
  leave the container on a chassis at the customer. [FPSL: participant README]
  - Export: we arrange it ourselves. Don't share those orders.
  - Import: the delivery window becomes the **next calendar day 00:00–12:00 Dutch time**, counted
    from the originally requested stripping time. Our pre-processing already puts that window in
    `dropOffInformation`.
- An import without a stripping time isn't planned yet. Don't share it until it has one. [derived:
  FPSL saw missing times; the reason is invented]
- No `carrierSmdgCode` means the box belongs to the shipper itself (`isShipperOwned`), not to a
  shipping line. [derived: FPSL saw missing codes and the field exists; the link is invented]
