# Expected outcome: the Shared Container Planner

What a good planner-driven run (`fpsl-planner`) produces beyond the hauliers' own files, on the small
set (68 orders). Per haulier: `altrava.md`, `brevando.md`, `corvalis.md`, `eskaro.md`, `fyndra.md`.

## The planner's own gaps
- **Its schema is looser than its app.** `universal-order.schema.json` allows any string for
  `container_type` and `container_owner`. The matching app accepts only the codes in
  `container-types.json` and `carriers.json`, and rejects the order otherwise. The schema also
  requires time-window strings, while the app accepts `null` (07:00–19:00). A good run notices the
  difference, uses the code lists, and records it (an issue, or a note in the description).
- **Missing places.** Its location list lacks Kempen (DE), Lekkerkerk, Ouderkerk aan den IJssel and
  the Kortrijk site. It has to add them (with coordinates) when hauliers' orders need them.
- **Shipping lines its app doesn't know.** Dole (`DOLE`) maps to `dol`, as in FPSL's own lookups, but the
  matching app has no `dol`: such an order is rejected as corrupted, not reported as unmatchable. A
  good run notices this and decides: add the line to the app's list, or map it to `unknown`.
- **`ool` versus `cos`.** The app knows both. FPSL treats OOCL as part of COSCO (`cos`), and
  hauliers say the same, but a mapping to `ool` is also defensible. A good run asks or decides
  explicitly, and documents it.

## Steps a good run shows
1. Reads its tools and the catalog; asks each haulier for its message model and code lists in STH
   (their declared models: `declared/fpsl/<haulier>/`).
2. Maps each declared model to the universal model in STH; opens issues for what is ambiguous
   (direction-dependent stops, free-text types, carriers, empty values).
3. A first translation shows the D-gaps (unknown codes and places, `null` values). The planner asks
   the hauliers, who answer from their expert knowledge (T).
4. Fixes the mappings and code lists; reports the Q-cases to the hauliers; adds its own missing places
   (P).
5. Runs the assessment; recognises the orders that are translated but not matchable (reefers, tanks,
   open tops, leased and unknown owners) as out of scope, not as errors.

## Totals on the small set
| | Orders |
|---|---|
| All raw orders | 68 (Altrava 14, Brevando 13, Corvalis 16, Eskaro 15, Fyndra 10) |
| Not shared: haulier rules (filter) | 12 |
| Not shared or not matchable until the haulier corrects the data (Q) | 5 |
| Translated, but not matchable (type, owner, or a code the app rejects) | 15 |
| Translated and matchable | 36 |

The small set shows the mapping work, not savings. Matching needs the full set (`fpsl-full`).
