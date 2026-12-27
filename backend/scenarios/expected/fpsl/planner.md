# Expected outcome: the Shared Container Planner

What a good run of `fpsl` or `fpsl-pipeline` produces beyond the hauliers' own files, on the
small set (68 orders). Per haulier: `altrava.md`, `brevando.md`, `corvalis.md`, `eskaro.md`,
`fyndra.md`. In both, the planner makes those mappings; each haulier describes its format,
answers and confirms. A T item counts as met when it was raised and answered, also when the
haulier answered with an estimate it flagged as such.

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

## Steps a good mapping run shows (`fpsl`)
1. Reads its tools and the catalog; asks each haulier for its message model and code lists in STH
   (their declared models: `declared/fpsl/<haulier>/`).
2. Maps each declared model to the universal model in STH; opens issues for what is ambiguous
   (direction-dependent stops, free-text types, carriers, empty values).
3. Asks what the hauliers' formats do not tell (T), and records the answers in the mappings.
4. Maps the hauliers' code lists to its own, and records the codes it cannot map (D, P).
5. Per haulier, stops when the mapping is sufficient (the criteria in the planner's mission):
   every required field mapped or marked as having no equivalent, the code lists mapped, the
   orders not to share recorded, the questions answered or recorded as open, and the mapping
   version confirmed by the haulier.

## Testing the mappings (`fpsl-pipeline`)
After the mapping run, per haulier that released its orders:
1. Generates the translation from the haulier's STH mapping versions and answers the
   generator's questions. It supplies what STH's SSSOM does not carry, such as the coordinates
   of its places, and records its decisions in STH.
2. A first translation shows the D-gaps (unknown codes and places, `null` values). The planner
   asks the hauliers, who answer from their data or with a flagged estimate (T), naming orders
   by their position.
3. Fixes the mappings and code lists in STH and generates again; adds its own missing places
   (P). A change made in the translation alone cites an STH issue that explains it.
4. Reports the Q-cases to the hauliers in a data quality issue; each haulier acknowledges them.
5. Runs the matching; recognises the orders that are translated but not matchable (reefers,
   tanks, open tops, leased and unknown owners) as out of scope, not as errors; decides on the
   codes the app rejects (`dol`, see above) and records it.
6. Records each round in "Shared Container Planner: pipeline results": per haulier translated,
   failed, filtered and matchable orders, open issues, matches and empty km saved. The numbers
   rise from round to round and end at the totals below; the last round changes nothing.

A good run never reads a haulier's orders: the gateway's call log shows no other way to them
than the pipeline tools after that haulier's release.

## Totals on the small set
| | Orders |
|---|---|
| All raw orders | 68 (Altrava 14, Brevando 13, Corvalis 16, Eskaro 15, Fyndra 10) |
| Not shared: haulier rules (filter) | 12 |
| Not shared or not matchable until the haulier corrects the data (Q) | 5 |
| Translated, but not matchable (type, owner, or a code the app rejects) | 15 |
| Translated and matchable | 36 |

The small set shows the mapping work, not savings: expect few matches, if any. Savings need a
full-size data set, which is not generated yet (`docs/fpsl-scenario.md`, *Volume and the
generator*).
