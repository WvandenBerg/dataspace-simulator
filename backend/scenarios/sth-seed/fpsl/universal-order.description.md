# UniversalOrder: toelichting van de Shared Container Planner

Beschrijving bij `universal-order.schema.json`, voor transporteurs die orders aanleveren. De planner gebruikt de orders in zijn matchingapplicatie, die alleen de waarden uit de codelijsten hieronder kent. Een order met een andere waarde kan de applicatie niet lezen.

## Codelijsten
- `container-types.json`: geldige waarden voor `container_type` (veld `code`, bijv.
  `container_45g1`), met hun categorie (veld `category`).
- `carriers.json`: geldige waarden voor `container_owner` (veld `code`, bijv. `msk`): de rederij die
  eigenaar is van de container. `lease` (gehuurd) en `unknown` (onbekend) zijn ook geldig.
- `locations.json`: plaatsen die de planner kent, met coördinaten (WGS84) voor `stops_locations`.

## Waarden
- `trade`: `IMPORT` of `EXPORT`.
- `stops_time_window`: ISO 8601. Een venster mag leeg (`null`) zijn; de applicatie neemt dan
  07:00–19:00 Nederlandse tijd op de dag van de order.
- `id`: uniek over alle orders; `company_reference`: het eigen ordernummer van de transporteur.

## Welke orders de planner kan matchen
- `trade` is `IMPORT` of `EXPORT`, en beide stops hebben coördinaten.
- Een tijdvenster begint niet na zijn eigen einde, en het venster bij vertrek eindigt niet na het
  begin van het venster bij aankomst.
- Het containertype valt in categorie 20G, 40G of L5G: droge containers van 20, 40 en 45 voet.
  Koel-, tank-, open-top- en flatcontainers, bakken en trailers worden niet gematcht.
- De eigenaar is niet `lease` of `unknown`.
- Een import wordt gematcht met een export op dezelfde dag, van dezelfde rederij en
  containercategorie.
