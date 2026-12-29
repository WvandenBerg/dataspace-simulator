# STH replay

A read-only replay of the Semantic Treehouse (STH) project of a scenario run, for people who
were not there. It shows the real STH frontend, with a timeline bar to move between moments of
the run (milestones). It is one container with no database, so it can run anywhere, for example
on Cloud Run.

## How it works

The agents change STH only through the gateway, which logs every call with its arguments
(`gateway-calls.jsonl` in the run export). If all those writes are creates, STH at a milestone
is the final STH minus everything created after that milestone.

1. `scripts/sth-replay.py reconstruct` copies the final database from the STH the run used. It
   only reads it. The copy goes into a throwaway STH (the replay stack, `compose.yml`), where
   the script deletes back to each milestone and dumps each state.
2. `scripts/sth-replay.py record` browses the project in that STH and keeps every request the
   frontend makes. It then loads each state and stores the responses.
3. `server.py` serves the frontend and, for the milestone in the visitor's cookie, the recorded
   responses. `timeline.js` is the bar that sets that cookie.

What the replay shows differs from the original STH in three ways:

- Visitors are logged in as **Replay viewer**, a plain user, because STH only shows issues to
  logged-in users.
- Every version is shown as **published**, because STH only lists draft versions to their
  maintainers, and the agents only made drafts.
- Only the project is kept. Other projects in the source database are removed, and so are the
  OAuth tokens.

## Making a replay

From the repo root. You need Docker, `uv`, and the STH repo (`../semantic-treehouse` below).

1. **Build STH at the run's commit**, the commit the run's STH ran (`git -C ../semantic-treehouse log -1`
   at the time of the run):

   ```bash
   COMMIT=179f4977437a27edb0f867d282bc56275dab58c8
   git -C ../semantic-treehouse archive --format=tar $COMMIT \
     | docker build -t sth-replay-sth:${COMMIT:0:8} --label sth.commit=$COMMIT \
         --build-arg STH_FRONTEND_CONFIG=default --build-arg STH_APP_VERSION_BUILD=${COMMIT:0:8} -
   ```

2. **Start the replay stack.** It listens on <http://localhost:8099> and has its own database:

   ```bash
   STH_REPLAY_IMAGE=sth-replay-sth:${COMMIT:0:8} docker compose -f sth-replay/compose.yml up -d
   ```

3. **Write `.local/runs/<run>/sth-replay/milestones.json`.** Each milestone is the state just
   before `at` (UTC). Choose the moments from the gateway log or the issue threads. A milestone
   may have a `page`, the frontend path the timeline opens for it, such as the issue that moment
   is about. Without one, the timeline reloads the page the visitor is on. `sthOrigins` lists
   the addresses the run's STH had (its `SERVER_HOST_NAME`): agents copy its links into their
   texts, and the replay points those at itself.

   ```json
   {
       "run": "fpsl-pipeline-2026-12-27",
       "project": "fpsl",
       "sthCommit": "179f4977437a27edb0f867d282bc56275dab58c8",
       "sthOrigins": ["http://localhost:4200"],
       "timezone": "Europe/Amsterdam",
       "milestones": [
           {"id": "start", "at": "2026-12-27T13:46:47Z", "title": "Start", "page": "/project/fpsl", "description": "The project as seeded."},
           {"id": "end", "at": "2026-12-27T14:21:57Z", "title": "End of the run", "description": "..."}
       ]
   }
   ```

4. **Reconstruct.** This takes a few minutes, and the final counts must match the export's
   `sth/README.md`:

   ```bash
   python3 scripts/sth-replay.py reconstruct .local/runs/<run>
   ```

   It stops if the log holds an update or a delete, or if something in the project is neither
   seed nor logged, for example an edit made by hand in the UI.

5. **Record.** It browses every specification, version, element, code list entry, mapping and
   issue once, then fetches the same requests for each milestone. That takes about half an hour
   for a run the size of FPSL:

   ```bash
   uv run --with playwright scripts/sth-replay.py record .local/runs/<run>
   ```

   If Playwright asks for it, first run `uv run --with playwright playwright install chromium-headless-shell`.
   The command fails if a response holds an e-mail address or the name of a removed project.

6. **Build and try the replay image:**

   ```bash
   docker buildx build sth-replay --load -t sth-replay:<run> \
     --build-arg STH_IMAGE=sth-replay-sth:${COMMIT:0:8} \
     --build-context bundle=.local/runs/<run>/sth-replay
   docker run --rm -p 8080:8080 sth-replay:<run>     # http://localhost:8080/project/<project>
   ```

7. **Stop the replay stack** when you are done:
   `STH_REPLAY_IMAGE=x docker compose -f sth-replay/compose.yml down -v`.

## Deploying to Cloud Run

Push the image to Artifact Registry and deploy it as a public service:

```bash
IMAGE=<region>-docker.pkg.dev/<gcp-project>/<repository>/sth-replay:<run>
docker tag sth-replay:<run> $IMAGE && docker push $IMAGE
gcloud run deploy sth-replay-<run> --image $IMAGE --region <region> \
  --allow-unauthenticated --port 8080 --memory 512Mi
```

The service keeps no state, so any number of instances can serve it.

## Using the replay

- The bar at the bottom shows the milestones. Choose one, or step with ◀ and ▶, and STH shows
  that milestone's page as it was at that moment (or, for a milestone without a page, the page
  you are on). Something created later answers "not found".
- A link can open a milestone: add `?state=<milestone id>` to any page URL, for example
  `/project/fpsl?state=drafted`.
- Exports (SSSOM, spreadsheets, SKOS) can be downloaded as they were at each milestone.
- Links and URIs that pointed at the STH of the run point at the replay. Inside spreadsheet
  exports they stay as they were.

## Limitations

- Only what the recording visited is there. Searching, filtering, and views the crawl did not
  open answer "Not recorded in this replay".
- Saving anything answers "This is a read-only replay".
- Dates such as "last updated" show their final values at earlier milestones too.
- Only creates can be undone, so a run in which agents update or delete through STH cannot be
  replayed this way yet.
