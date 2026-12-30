# Scenarios

A scenario fills a new dataspace with participants and entries. The dataspace remembers its scenario
and can be reset to it.

| Scenario | About | Try |
|---|---|---|
| `construction-demo` | Three construction firms exchanging product passports, BIM models and steel certificates. The first dataspace, Demo, comes from this one. | The steps in the main README |
| `digilab` | DigiLab TK institutes sharing greenhouse-gas and air-quality measurements | Search for data in OGC SensorThings |
| `fair2grow` | Greenhouse experiment data, with the publisher's own data model in the hub | As NLR, search for data in "FAIR2Grow on SAREF4AGRI": WUR's export joins at 78% coverage |
| `fuse4ccam` | Nine providers of automated-driving data. One entry is broken on purpose, for the Metadata Validator. | Use a profile of your own (see below) |
| `fuse4ccam-uc3` | Live traffic data from Helmond and Hamburg for traffic management | |
| `pliades-uc4` | Vehicle recordings to train and test driver assistance | As AVL, search for data in "[ROS 2 profile] GNSS Fix": CERTH's data joins at 95%, NMEA logs at 60%, and Prague's positions only below the default threshold of 50% |

For the searches, first switch on the Vocabulary Hub. Search once without alignments and once with
them to see what they add. What is real and what is made up is in each scenario's description.

## A catalog profile of your own

You can also upload a profile in the hub, in its Catalog profiles tab. An example to try in a FUSE4CCAM
dataspace is an illustrative CCAM-DCAT-AP: mobilityDCAT-AP 3.0.0 plus one mandatory field, the SAE
J3016 automation level.

1. Add nine files to the upload: `ccam-dcat-ap_draft_shacl.ttl` and `vocabulary-subset.ttl` from
   `fuse4ccam/`, and all seven from `catalog-profiles/mobilitydcat-ap-3.0.0/`.
2. Set its data standard field to "dataset distribution > Conforms to", and use it for the catalog.

The search now offers automation level, which no entry fills until someone publishes one with it. Until
then the Metadata Validator counts every entry as failing.

## Layout

```text
scenarios/
  digilab/                  one folder per scenario, or per group that shares files
    digilab.json            every .json file directly in the folder is a scenario
    content/                the data behind the entries
    catalog-export.ttl      what its Vocabulary Hub holds
    vocabulary-subset.ttl   the code-list concepts its entries use
  catalog-profiles/         SHACL files of the catalog profiles, shared by the scenarios
```

Paths in a scenario file are relative to its own folder. What is not there is looked up here, in
`scenarios/`, so every scenario can use `catalog-profiles/`.

## The scenario file

Needed: `id`, `name`, `participants` and `assets` (the entries). Start from
`construction-demo/construction-demo.json`. Optional:

- `description`: shown when you make a dataspace.
- `catalogProfiles`: profiles to install in the hub, each with its `files` and optionally the field
  that names an entry's data standard (`dataStandardPath`). The first becomes the catalog's profile.
- `catalogExport`: a Semantic Treehouse catalogue export, with profiles and alignments.
- `metadataLanguage`: the language tag for titles, descriptions and other free text, e.g. `en`.

An entry gives its metadata in `dcatFields.record`, with CURIEs as keys. Its data is in a text file
of any format, named by `contentFile`, or inline as JSON in `content`.

Other keys are ignored, so a scenario file can also hold settings for other programs.

After a change, run `docker compose restart sim-backend` and reset the dataspace to its scenario. If a
scenario is not valid, the backend does not start; `docker compose logs sim-backend` says why.

## Scenarios in another folder

Set `EXTRA_SCENARIOS_DIR` in `.env` to a folder with the same layout, as an absolute path or one that
starts with `./` or `../`, and run `docker compose up -d`. Its scenarios appear next to these. Each
needs an `id` that is not in use yet.

## Vocabulary subsets

The Metadata Validator needs the code-list concepts that entries refer to. After changing the entries
of a scenario with a `vocabulary-subset.ttl`, make it again from the main folder. Pass the shapes and
range files of the profile it uses; for `fuse4ccam`, `fuse4ccam-uc3` and `pliades-uc4`:

```bash
S=fuse4ccam
P=scenarios/catalog-profiles/mobilitydcat-ap-3.0.0
IMG=$(docker compose config --images | grep shacl-validator)
docker run --rm -v "$PWD":/w --entrypoint sh $IMG -c \
  "cd /app && poetry run python /w/scripts/vocabulary-subset.py /w/scenarios/$S/$S.json /w/$P/*shapes.ttl /w/$P/*range*.ttl" \
  > scenarios/$S/vocabulary-subset.ttl
```
