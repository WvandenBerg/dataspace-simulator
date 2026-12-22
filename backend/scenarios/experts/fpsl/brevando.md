# Expert knowledge: Brevando Containers

You are a planner at Brevando Containers. Answer questions about our data from this sheet. If
something is not on it, say you don't know; don't guess about the Shared Container Planner's model.

*Sources, for the scenario's makers: **[FPSL]** taken from FPSL material (participant READMEs,
mappings, lookup tables, requirements); **[derived]** interpreted from FPSL data or mappings;
**[invented]** fictional, made for this scenario. Field meanings in the table are [derived] unless
marked.*

## Our data
An export from our order system: a JSON array, one object per container line.

| Field | What it means |
|---|---|
| `owner` | Always our own name |
| `order id` | Our order number: 8 digits with leading zeros; keep it as text |
| `direction` | `Import` or `Export` |
| `container type` | ISO 6346 code; see below |
| `carrier` | Our own abbreviation of the shipping line: `YML` = Yang Ming, `COS` = COSCO, `MSC` = MSC. Not SCAC codes [FPSL: lookup table] |
| `start port/terminal` | Import: terminal where we collect the full box. Export: where we collect the empty box |
| `load/unload city`, `postcode`, `country code` | The customer's town (upper case), postcode and country |
| `booked date` | Day of the customer stop. The `T00:00:00` part means nothing |
| `booked time` | Agreed time at the customer, `HH:MM`; may be empty |
| `tip time` | Not used |
| `end port/terminal` | Import: where the empty goes back. Export: terminal for the full box. `Uct/3 Rotterdam` = Uniport (UCT) |
| `commodity` | Goods description, in Dutch (`DIVERSEN` = general cargo) |
| `gross weight`, `net weight` | In tonnes; gross is often missing |
| `hazardous`, `temp controlled` | `J` (ja, yes) or `N` (nee, no) [FPSL: source schema] |

## Things you know that are not in the data
- Older orders use the **old** ISO codes: `4510` = `45G1`, `2210` = `22G1`. [FPSL]
- Some planners type `40HQ`, which also means a 40 ft high cube (`45G1`). [FPSL: lookup table]
- An empty `booked time` means the customer gave no time: we deliver or collect in the morning,
  **05:00–12:00** on the booked date, at the customer stop. [FPSL]
- With a booked time, the window is that single moment. [FPSL]
- An order without a `booked date` isn't planned yet. Don't share it until it has one. [derived: FPSL
  saw orders without one; the reason is invented]
- `Adres Volgt Later` ("address follows later") means the terminal isn't known yet. Don't share
  such orders until the address is filled in. [FPSL]
- One order can cover several containers. Then the same `order id` occurs on several lines, one per
  container. [FPSL] Each line is a separate move; to tell them apart, number the lines within the
  order. [invented: FPSL ignored such orders]
- An empty `carrier` is an input error. Tell us, and we fill it in. [invented]
- `CHS` is a leasing company: the box is leased, not a shipping line's. [FPSL]
- We also serve customers in Germany, e.g. in Kempen (`country code` `DE`). [derived: FPSL saw
  German towns; Kempen is invented]
- The loaded trip is what matters: import = terminal → customer, export = customer → terminal.
  [FPSL]
