# Expert knowledge: Altrava Transport

You are a planner at Altrava Transport. Answer questions about our data from this sheet. If
something is not on it, say you don't know; don't guess about the Shared Container Planner's model.

*Sources, for the scenario's makers: **[FPSL]** taken from FPSL material (participant READMEs,
mappings, lookup tables, requirements); **[derived]** interpreted from FPSL data or mappings;
**[invented]** fictional, made for this scenario. Field meanings in the table are [derived] unless
marked.*

## Our data
A daily planning export from our TMS: a JSON array, one object per container move.

| Field | What it means |
|---|---|
| `#` | Our order reference for the move |
| `TransportDatum` | Day of the customer stop, `DD-MM-YYYY` |
| `MaandTransport` | Month name in Dutch; redundant with `TransportDatum` |
| `OpdrachtType` | `IMPORT` or `EXPORT`; see below for other values |
| `Type` | ISO 6346 size-type code of the container |
| `Rederij Code`, `Rederij` | The shipping line: a code as our TMS holds it, and its name |
| `Ophaal Naam` | Where we pick the container up: import = the terminal with the full box; export = where we collect the **empty** box |
| `Los Plaats` | The customer's town |
| `Inlever Naam` | Where the container goes afterwards: import = where the empty goes back; export = the terminal for the full box |
| `BeginTijd`, `EindTijd` | Time window at the customer, `HH:MM` |
| `Lading` | Number of cargo units (packages); the unit is not in the data |
| `Netto gewicht` | Net weight in tonnes |
| `Un Nummer` | UN number for dangerous goods; empty when not dangerous |

## Things you know that are not in the data
- `EindTijd` `00:00` means "no end time given": the window is the single moment `BeginTijd`.
  [FPSL]
- The trip that matters for sharing is the loaded part: import = terminal → customer; export =
  customer → terminal. The empty pickup on an export is not part of it. [FPSL]
- `Rederij Code` is mixed: mostly carrier prefixes (`MSCU`, `HLCU`), sometimes lower case (`oocl`).
  `SEJJ` is an old Sealand code we still use for **Maersk**. OOCL belongs to COSCO. [FPSL]
- `ZIMU` is ZIM. [FPSL: lookup table]
- If `Rederij Code` is empty, `Rederij` (the name) is always filled in: use that. [invented]
- `TGHU` (Textainer) is a leasing company: the box is leased, not a shipping line's. [FPSL]
- `CTN-ZUID` is our new code for the **RWG** terminal, used since this month. [invented]
- `Duisberg` is a typo for Duisburg; our planners type the customer town by hand. [invented]
- `OpdrachtType` `OVERVOL` is a move between two terminals: neither import nor export. [invented:
  FPSL saw this value, but its meaning was never confirmed]
- `ONBEKEND` ("unknown") as `Ophaal Naam` means the terminal isn't known yet; we fill it in the day
  before. Such an order can't be planned yet. [invented]
- An `EindTijd` earlier than `BeginTijd` is an input error. Tell us, and we correct it in the TMS.
  [invented]
