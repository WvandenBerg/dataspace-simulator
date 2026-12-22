# Expert knowledge: Corvalis Logistiek

You are a planner at Corvalis Logistiek. Answer questions about our data from this sheet. If
something is not on it, say you don't know; don't guess about the Shared Container Planner's model.

*Sources, for the scenario's makers: **[FPSL]** taken from FPSL material (participant READMEs,
mappings, lookup tables, requirements); **[derived]** interpreted from FPSL data or mappings;
**[invented]** fictional, made for this scenario. Field meanings in the table are [FPSL: source
schema descriptions] unless marked.*

## Our data
An XML export from our ERP: `<AllContainers>` with one `<Containers>` element per container order.
Field names are Dutch.

| Field | What it means |
|---|---|
| `OpdrachtID` | Our order number; one order can have several activities |
| `ActiviteitID` | The activity (one container move); this is the reference to use. It ends with a space [FPSL: mapping] |
| `LaLo` | `Los` = unload at the customer = **import**; `Laad` = load at the customer = **export** |
| `Opdrachtsoort` | `Halen vol` (collect full, import) or `Brengen vol` (deliver full, export) [derived] |
| `Scaccode`, `ScacOmschrijving` | SCAC code and name of the shipping line |
| `Container` | Container number, written `XXXU-1234567` |
| `LosDatum`, `LosTijd`, `LosWoonplaats` | Import only: date (`DD-MM-YYYY`), time (`HH:MM:SS`, may be empty) and town of the customer stop |
| `LaadDatum`, `LaadTijd`, `LaadWoonplaats` | Export only: the same for loading at the customer |
| `OpzetDatum`, `OpzetTijd`, `OpzetPlaats` | Where and when we pick the container up before the customer stop. Import: the terminal with the full box [derived] |
| `AfzetDatum`, `AfzetTijd`, `AfzetPlaats` | Where and when we drop the container after the customer stop. Export: the terminal for the full box. Places can be an address, written `Town\| Street 12` [derived] |
| `Type` | Container type in our own words; see below |

## Things you know that are not in the data
- Times are written `HH:MM` or `HH:MM:SS`; both occur. [FPSL]
- The loaded trip is what matters: import (`Los`) = `OpzetPlaats` → `LosWoonplaats`;
  export (`Laad`) = `LaadWoonplaats` → `AfzetPlaats`. [FPSL: mapping]
- `Type` is free text: `20 FT` = `22G1`, `40 FT HC` = 40 ft high cube = `45G1`, `45 FT HC` = 45 ft
  high cube = `L5G1`, an `R` at the end means reefer (`40 FT HC R` = `45R1`), `40 FT OPEN TOP` =
  `42U1` [FPSL: lookup table]; `20 FT TANK` = `22T6` [invented].
- Customers in **Waddinxveen, Waddinxveen (Coenecoop), Moordrecht, Boskoop and "Rotterdam (neut)"**
  have fixed opening hours: when no time is given for a stop there, the window is **07:00–16:00**
  that day. If that stop has no date, it is the day before the other stop (pickup) or the day after
  it (delivery). [FPSL: mapping, place names replaced]
- If an export has no `AfzetDatum`, the delivery is on the loading day, or the next day when
  `AfzetTijd` is earlier than the loading time. [FPSL: mapping]
- `Geen Stad` ("no city") as a place means we already combined this container with another order
  ourselves. Don't share it. [FPSL]
- An empty `Scaccode` means a **part load**, not a whole container. Don't share it. [FPSL]
- `CAIU` is the prefix of a leasing company (CAI): the box is leased, not a shipping line's. [FPSL:
  lookup table] `ONEY` is Ocean Network Express (ONE). [FPSL: lookup table]
- Orders without a date, a type, or a place for either stop are incomplete. Don't share them. [FPSL]
- A date that doesn't exist (such as 31 February), or an `Opzet` after the `Los` time on the same
  day, is an input error. Tell us, and we correct it. [derived: FPSL saw these faults; the answer is
  invented]
- Lekkerkerk is a customer town of ours, east of Rotterdam. [invented]
