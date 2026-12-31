# Singapore Bus & Train

Singapore bus stops, live bus arrivals, MRT and LRT stations and service alerts, using the LTA DataMall API. This repo has four parts:

- **Web app**: a mobile-friendly page and a small API. Run it on your computer or on AWS. See [Web app](#web-app).
- **`sg_transport.py`**: the same from the command line. See [CLI.md](CLI.md).
- **School finder**: a page of its own that finds schools near an address, with travel times. See [School finder](#school-finder).
- **MCP server**: the same for AI assistants such as Claude, [on your computer](mcp-server/local/) or [hosted on AWS](mcp-server/api-gateway/), with [AgentCore Gateway](mcp-server/agentcore-gateway/) as an option. See [mcp-server](mcp-server/).

[Project page](https://nathanielng.github.io/sg-transport/)

## Web app

| Favorites | Nearby | Map |
|:---:|:---:|:---:|
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/readme/favorites-dark.png"><img src="docs/screenshots/readme/favorites.png" width="260" alt="Favorites tab with stops grouped by distance, live arrival times and how full each bus is"></picture> | <picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/readme/nearby-dark.png"><img src="docs/screenshots/readme/nearby.png" width="260" alt="Nearby tab with favorite stops listed first"></picture> | <picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/readme/map-dark.png"><img src="docs/screenshots/readme/map.png" width="260" alt="Map tab with a stop popup showing arrivals"></picture> |

| Search by name | Search by postal code | MRT map | MRT station |
|:---:|:---:|:---:|:---:|
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/readme/search-dark.png"><img src="docs/screenshots/readme/search.png" width="195" alt="Search results with matching stations, places and bus stops"></picture> | <picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/readme/postcode-dark.png"><img src="docs/screenshots/readme/postcode.png" width="195" alt="Bus stops within 500 m of a postal code"></picture> | <picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/readme/mrt-dark.png"><img src="docs/screenshots/readme/mrt.png" width="195" alt="MRT tab with every MRT and LRT line in its official colour"></picture> | <picture><source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/readme/mrt-station-dark.png"><img src="docs/screenshots/readme/mrt-station.png" width="195" alt="An MRT station with its station codes and a button for the bus stops nearby"></picture> |

*Screenshots use public stops around Orchard Road.*

- A search box at the top finds stops by road name, description or code, matching both short and full forms ("Bt Timah" or "Bukit Timah"). The short forms are listed in `ABBR` in `build/app.py`
- A bus number in the same box ("8", "117m", "bus 123") lists that service first, then its variants and other numbers that start with it. Pick one for its route, with its buses on it. See [One bus service](#one-bus-service)
- The same box takes a postal code, address or place name, and lists the stops within 500 m of it (needs a [OneMap](https://www.onemap.gov.sg/apidocs/) login, see below)
- **Favorites** tab: stops within 250 m of each other are grouped, nearest group first. Tap a name to rename it; removal can be undone
- **Nearby** tab: stops within 500 m of you, with your favorites in their own section
- **Map** tab: pins for nearby stops, plus amber star pins for all your favorites. Tap a pin for arrivals and to add or remove a favorite. After moving the map, **Search this area** shows up to 10 stops nearest its centre (within 1 km)
- Every map (**Map**, **MRT**, **Route** and a bus service's) has two location buttons. **Refresh** finds you again and centres the map on you; on **Map** it also fetches the stops around you if you have moved 100 m or more. **Follow** keeps the map on you as you move, and stops by itself after 5 minutes (`FOLLOW_MINUTES` in `bus-index.html`), when you tap it again, or when you leave that map. Drag the map and it stays where you put it, while your dot keeps moving; Refresh brings it back. Following pauses while the page is hidden or the phone is locked. The page needs https for any of this
- Searching a station name lists matching MRT and LRT stations; pick one for the bus stops within 500 m. Zoom in on the map to see stations
- Arrivals show the next three buses for each service and where the first is heading. Each tile says whether that bus has seats, standing room or limited standing, and marks wheelchair-accessible buses. An icon tells a single-decker (one row of windows), a double-decker (two rows) and a bendy bus (two halves) apart; there is none when LTA doesn't say which it is. Italic times come from the timetable, not live tracking
- In a **Map** popup, tap a bus to see where it is right now
- **First and last bus** under a stop's arrivals lists each service's times for weekdays, Saturdays and Sundays
- **MRT** tab: a map of every MRT and LRT line in its official colour, with stations. Tap a station for its codes and the bus stops near it; tap a line in the key to pick it out, and a **Show crowd levels** button colours its stations by how busy they are now. Zoom in far enough and a **Show exits** button lists the station exits (A, B, C and so on), each with its own bus stops nearby
- **Route** tab: journeys between two stops, stations, postal codes, places or your location, by bus, MRT and LRT or a mix. See [Journey planning](#journey-planning). A **Route here** button in map popups starts one
- **Follow this journey** under a route result shows where you are along it, how many stops are left and when to get off. See [Following a journey](#following-a-journey)
- A warning button appears in the header when LTA has train or bus notices, and turns red during a train disruption
- **History** on the Route tab lists your past searches. Tap one to see its result again, refresh it, or remove it with its ✕. See [Saved searches](#saved-searches)
- Favorites, saved route searches and the light/dark theme stay in the browser's `localStorage`
- Has an iPhone home screen icon
- Fits the screen it is on. Phones held upright get one column with the tabs along the bottom. Laptops, tablets and phones held sideways get the tabs down the left edge, stops as cards, and on the **Route** and **MRT** tabs the controls beside a full-height map. The width where it changes (760 px) is `SIDE` in `bus-index.html`, which must match the `@media` line in its styles

### Three ways to run it

| Option | What you need | Good for |
|---|---|---|
| [1. On your computer](#option-1-run-it-on-your-computer) | Python 3 and an LTA DataMall key | Trying it out and development |
| [2. CloudFormation](#option-2-deploy-with-cloudformation) | An AWS account and the AWS CLI | Hosting it, to use on your phone |
| [3. GitHub push](#option-3-deploy-on-every-github-push) | Option 2's needs, your own fork and a GitHub connection | Releasing changes automatically with CodePipeline |

Get a free LTA DataMall key [here](https://datamall.lta.gov.sg/content/datamall/en/request-for-api.html).

### How it works on AWS

![Architecture: a browser reaches CloudFront, which serves the page from S3 and forwards /api/* through API Gateway to Lambda, which calls LTA DataMall and OneMap. An optional pipeline deploys from GitHub.](docs/architecture.svg)

CloudFront adds the API key on the server side, so the browser never sees it and no CORS is needed.

| Route | Purpose |
|---|---|
| `GET /firstlast?code=` | First and last bus times at a stop, for weekdays, Saturdays and Sundays |
| `GET /crowd?line=` | How busy the stations of a line are (`NS`, `EW`, `NE`, `CC`, `DT`, `TE`, `BP`, `SK` or `PG`) |
| `GET /alerts` | Train disruptions and train and bus notices from LTA |
| `GET /nearby?lat=&lon=&radius=` | Stops within `radius` km (0.1 to 5, default 0.5), nearest first |
| `GET /stop?code=` | One stop by code |
| `GET /arrival?busStopCode=` | Live arrivals |
| `GET /places?q=` | Up to 3 places matching a postal code or address (OneMap) |
| `GET /search?q=` | Up to 30 stops matching road name, description or code, and up to 8 bus services if `q` looks like a bus number |
| `GET /service?no=` | A bus service's stops, in order, for each direction |
| `GET /buses?no=&direction=` | Where a service's buses are now, in one direction (`1` or `2`) |
| `GET /route?from=lat,lon&to=lat,lon` | Up to 3 journeys. Also takes `planner` (`onemap` or `own`, default `own`), `mode` (`both`, `bus` or `rail`), `walk` (metres, 100 to 1500, default 600) and, for `own`, `transfer` (minutes each change costs, 0 to 30, default 5) |
| `GET /commutes?from=lat,lon&to=lat,lon;lat,lon&leave=2027-01-06T06:45` | The quickest journey to each of up to 16 places, leaving at that time. Also takes `planner` (`onemap` or `own`, default `onemap`) and `walk` (default 900). With `by=drive` it gives driving times and distances from OneMap instead, and needs no `leave` |

#### Bus data on AWS

Most routes need LTA's lists of bus stops, routes and services, which take about 88 calls to fetch. A copy of them is kept in a private S3 bucket, so that a new Lambda reads three files instead:

- **Making it:** a second Lambda (`build/datafn.py`) fetches the lists and stores them, just after the first deployment, and after any that changes how they are fetched. A deployment does not wait for it, or fail if LTA does.
- **Refreshing it:** the first request that finds the copy more than a day old uses it and asks for a new one in the background. The old one is used for 10 minutes at most before the Lambda looks again. After a long break, that first search uses lists as old as the break.
- **Without it:** if the copy is missing, damaged or out of reach, the API fetches from LTA as before (4 to 12 s or more) and asks for a new copy.
- **Access:** nobody but the two Lambdas is given access. The API can only read the copy and start the data function; the data function can only write and delete the copy.
- **Cost:** well under a cent a month: less than 1 MB in S3, and a few requests and some seconds of Lambda time on days the app is used.

To fetch a new copy yourself, for example after changing the LTA key:

```bash
aws lambda invoke --invocation-type Event --function-name $(aws cloudformation describe-stack-resource \
  --stack-name <stack> --logical-resource-id DataFunction --query StackResourceDetail.PhysicalResourceId --output text) /dev/null
```

Each Lambda also keeps the lists in `/tmp` until they are a day old. `local_server.py` does the same in your temp folder, without S3, and starts fetching them as soon as it starts.

### One bus service

Search for a bus number and pick the service. It opens with its stops in order and a map of them, one direction at a time.

- **Buses** are blue markers on the map, and blue circles on the list between the stop each has left and the one it is heading for. Tap one for its next stop, how full it is and what kind of bus it is. Tap a stop for its arrivals.
- **Positions come from LTA** and are never worked out from the timetable. The page says when they were read. It asks again every 30 seconds for 5 minutes (`BUS_REFRESH` and `BUS_MINUTES` in `bus-index.html`), while the service is open and the page in sight; after that, tap refresh. Ones older than 75 seconds turn grey.
- **When there are none** it says so, and whether LTA lists any buses at all. Buses that LTA only knows from the timetable are not shown.
- **How they are found:** LTA has no list of a service's buses. It gives the next three buses for one stop at a time, with a position for each that is tracked. So the API asks up to 8 stops spread along the route, places each bus on it, and counts a bus that several stops know of once. More than three buses close together between two of those stops can hide one, and a bus near the last stop may not show. An answer is used again for 15 seconds.
- **The line on the map** joins the stops. LTA doesn't give the road between them, so a bus can be beside it.

### Journey planning

The **Route** tab has two planners, and a switch for **OneMap**, **Our planner** or **Both**. Each planner gives the same kind of answer: up to three journeys, each made of walks, bus rides and train rides, drawn on a map. Bus legs show live arrivals at the stop where you board.

| | **OneMap** | **Our planner** |
|---|---|---|
| Source | OneMap's public transport planner | LTA bus routes and frequencies, and the MRT and LRT lines in the page |
| Times | From the timetables, for leaving now | Estimates: distances, average speeds and half the gap between buses |
| Fares | Yes | No |
| Needs | A OneMap login, as for [place search](#place-search) | Nothing extra |
| Options | Travel by, walk up to | Travel by, walk up to, and how much each change costs |

Whichever is chosen, the list is shortest time first, and each journey says where you first board: the bus stop's number and name, or the station.

- The time counts from now until you arrive. OneMap's times start when you set off, so the minutes until then (`startsIn` in the API's answer) are added, and shown as "set off after". Ours include the usual wait.
- **Each change costs** affects which journeys our planner picks, not their order on the page. The CLI and the MCP servers still count it in the order.

If OneMap is not set up, the page switches to our planner and says so.

**Both** asks the two at once and puts their journeys in one list, each marked with who found it:

- The first planner to answer is shown straight away, and the other's journeys join the list. If one fails, the page says so and shows the other's.
- A journey both found is shown once: the same lines and buses in the same order, boarding and getting off within 400 m of each other. It has OneMap's times, fare and path, with our estimate beside them.
- As one planner reads timetables and the other estimates, the order between them is approximate.

#### Saved searches

Finished searches are kept in the browser, and reused when both ends, the planner and its options are the same. "My location" counts as the same within 25 m. **History** lists them, newest first, with where from, where to and when. It also sets how long they are kept (or turns saving off), clears them, and downloads them as a JSON file.

- Tap a past search to see its result as it was, or its ↻ to run it again now. Both put its own planner and options back in the form; your usual ones return when the page is reloaded, unless you change one. Its ✕ removes that search alone.
- "My location" in a past search is where you were then, shown as "My location near Bishan". Refreshing starts from there, not from where you are now.
- Searches are kept until you clear them, unless you choose 2 hours, 24 hours or 7 days. Kept without a limit, a result answers the same search made again for 24 hours; after that the planner is asked afresh. The list opens saved results of any age.
- A saved result says when it was worked out. Its waits, and which services run, are for that time, so **Refresh** asks the planner afresh and updates the entry.
- With **Both**, an answer from only one planner, because the other failed, does not replace a full one, and the same search asks again.
- Live bus arrivals are never saved. They are fetched each time a journey is shown.
- At most 200 searches are kept (`HISTORY_MAX`), and the oldest make way when they pass about 1.5 MB or the browser runs out of space. Failed searches and ones that found nothing are not kept.
- The history and the downloaded file include the places searched for, "My location" among them. They are not sent anywhere.

#### Following a journey

Open a journey on the **Route** tab, saved ones included, and tap **Follow this journey**. A panel takes the place of the search form: the part you are on, the stops left, where to get off, and what comes after. It says "Get ready" with two stops to go and "Get off at the next stop" as you reach the stop before yours, with a beep for each. On other tabs a bar shows the same headline. Following ends when you arrive, when you tap **Stop**, or after twice the journey's time plus half an hour (at least 1 hour, at most 4).

- **On a bus** it goes by GPS. It works out that you have boarded, got off, gone past your stop, or are on another road or going the wrong way, and then offers **Plan again from here**. It can't tell which bus you are on when several share the road.
- When several services will do, choose yours under **I'm on bus**. If yours takes other roads, the page has no list of its stops and goes by the distance to where you get off.
- **On a train** there is little or no GPS underground. Tap **I'm on board** as the train leaves; from then on the stops left are an estimate from travel times, labelled as one. Choosing your station under **I'm at** corrects it. An estimate never says that you have arrived: check the station signs. Above ground, GPS takes over.
- With no usable location for 25 s the page says so and estimates. Fixes less accurate than 100 m (200 m on trains) are ignored, and so are sudden jumps.
- **Keep the page open and the screen on.** Browsers give a page no location while the phone is locked or another app is in front, and the page can't warn you then. It asks the browser to keep the screen on and says whether that worked (iPhones need iOS 16.4, or 18.4 from a home screen icon, and Low Power Mode can refuse). Open the page again and it picks up where you are; if it was closed, one tap on **Carry on** does.
- iPhones don't let pages vibrate, and silent mode mutes the beep.
- Your location is used in the page only. It is not sent, and the fixes are not stored. The journey and how far along it you are stay in `localStorage` until following ends.

The progress logic is the part of `bus-index.html` between the `<follow>` marks: functions that touch neither the page nor the clock, tested on simulated trips.

#### Where the time goes

Our planner takes about 0.1 s once it has the bus data. The slow search is the first one after a deploy or an idle period, when a new Lambda starts with an empty `/tmp`. Fetching the data from LTA takes 88 calls on a network of Singapore's size, in 11 rounds of 8; the [copy in S3](#bus-data-on-aws) takes three. OneMap's time is mostly OneMap's own.

| First search, by how long LTA takes to answer a call | Fetching from LTA | With the copy |
|---|---|---|
| 0.3 s | 3.9 s | 1.1 s |
| 1 s | 11.6 s | 1.3 s |

These are from `tools/bench_cold_start.py`, on a computer with stand-ins for LTA and S3 (S3 answering in 0.05 s and 0.1 s). Lambda's own start-up comes on top of both.

#### How our planner works

Our planner (`plan_own` in `build/app.py`) uses RAPTOR, a standard public transport routing method (Delling, Pajor and Werneck, 2012), with average waits in place of a timetable. Each round scans whole bus services stop by stop, and searches each MRT and LRT line (a small graph, so branches and loops work). Round *k* gives the quickest journey with *k* rides, so one search gives the quickest journey for each number of changes, up to seven. The change cost then ranks those journeys; it is not part of the search. If that gives fewer than three journeys, it searches again without the best journey's longest ride.

- Walks link stops and stations up to 400 m apart, and come only between two rides; a walk to a station is measured to its nearest exit.
- Buses that run between the same two stops are shown as one leg ("174, or 77, 174e"), with the shorter wait of having several to choose from.
- Bus services that only run at other times of day, such as peak-hour services, are left out.
- The same buses and trains in the same order are offered once, from wherever boarding them is quickest.
- The speeds, waits and walking limits are constants at the top of that section, for tuning.

On a made-up bus network the size of Singapore's (5,200 stops, 600 services), with the real MRT and LRT lines, 40 trips of 4 to 28 km took on one CPU core:

| Travel by | median | 90th percentile | slowest |
|---|---|---|---|
| Bus and train | 70 ms | 133 ms | 154 ms |
| Bus only | 56 ms | 116 ms | 148 ms |
| Train only | 1 ms | 4 ms | 5 ms |

The graph takes about 0.2 s to build, once a day. The Lambda has 1,769 MB of memory, which is what gives it a whole CPU core; with less, Lambda gives it a share of one and the planner slows down to match.

To measure it yourself, on the made-up network or on LTA's real data:

```bash
uv pip install python-dotenv               # or: pip install -r requirements.txt
python3 tools/bench_route.py               # made-up network (tools/synthetic_network.py): no key needed
python3 tools/bench_route.py --real        # LTA's real data: needs LTA_API_KEY in .env, fetched once a day
python3 tools/compare_planners.py 1999d86  # against an earlier commit (here, the planner before RAPTOR)
```

`compare_planners.py` checks both speed and whether the two versions find equally good journeys. Add `--search-only` to compare the searches alone, without the shorter wait given afterwards to legs that several buses make. Against the planner before RAPTOR, the searches agree on all 200 trips and settings tried.

The MRT and LRT data comes from the page: `build/build.py` writes it into the Lambda code, and `local_server.py` reads it from the page.

### Tests

```bash
uv pip install -r requirements-dev.txt     # or: pip install -r requirements-dev.txt
python3 -m pytest                          # about 260 tests, offline, in about a minute
npm install --no-save jsdom                # optional, with Node.js: also tests the page
python3 -m pytest -m live                  # LTA DataMall for real, journey planner included: needs LTA_API_KEY in .env
```

The offline tests replace LTA and OneMap with fakes, and run the journey planner on a small hand-built network, where the right answers are known, and on the made-up network in `tools/synthetic_network.py`. They also check that `bus-stop-finder.yaml` matches what `build/build.py` makes, connect a real MCP client to the local MCP server, and call the hosted one's code as API Gateway and AgentCore Gateway would. The live tests are skipped when no key is set, and the page tests (`tests/page/`) when Node.js or jsdom is missing.

### Files

| Path | What it is |
|---|---|
| `bus-index.html` | The web page |
| `school-finder.html`, `build/schoolsfn.py` | The school finder, and the function that makes its list of schools |
| `local_server.py` | Runs the app on your computer (option 1) |
| `build/app.py` | API Lambda code |
| `build/datafn.py` | Copies LTA's bus lists to S3, for new Lambdas |
| `build/keyfn.py` | Custom resource: creates or reads the API key in Parameter Store |
| `build/pagefn.py` | Custom resource: uploads the page and icon to S3 |
| `build/template.tpl.yaml` | Template source, with placeholders |
| `build/build.py` | Inlines the code, page and icon into the template |
| `build/lambda_code.py` | Puts the page's MRT and LRT data into the API code, for `build.py` and the hosted MCP server |
| `build/lines.py` | Refreshes the MRT and LRT line data in the page from the LTA train timetable |
| `build/stations.py` | Refreshes the MRT and LRT station list and exits in the page from data.gov.sg |
| `build/apple-touch-icon.png`, `build/icon.svg` | Home screen icon and its source |
| `transport_core.py` | What the command line and the MCP servers share: calls `build/app.py` and shortens its answers |
| `sg_transport.py` | The command line |
| `mcp-server/` | The MCP server: its tools, and a folder for each way to run it |
| `tools/bench_route.py` | Times the journey planner on random trips |
| `tools/bench_cold_start.py` | Times a new Lambda's first search, with and without the copy in S3 |
| `tools/compare_planners.py` | Compares the journey planner with an earlier commit's, for speed and answers |
| `tools/synthetic_network.py` | A made-up Singapore-sized bus network, for testing without an LTA key |
| `tests/` | The test suite (pytest); `pytest.ini` and `requirements-dev.txt` go with it |
| `bus-stop-finder.yaml` | **Generated** app template. Do not edit by hand |
| `pipeline.yaml` | Deployment pipeline |

After changing the page or anything in `build/`, run `python3 build/build.py` and commit the regenerated `bus-stop-finder.yaml`.

### Option 1: Run it on your computer

```bash
git clone https://github.com/nathanielng/sg-transport.git
cd sg-transport
cp .env.example .env        # then add your LTA_API_KEY
python3 local_server.py
```

Open http://localhost:8000. No packages or AWS account are needed. `local_server.py` serves the page and runs the same API code as the Lambda. It listens on your computer only, so you cannot open it from your phone.

### Option 2: Deploy with CloudFormation

The generated template is self-contained. With the defaults, it creates everything, including the CloudFront distribution. It is larger than 51,200 bytes, so CloudFormation needs an S3 bucket of yours to upload it to:

```bash
aws cloudformation deploy --stack-name bus-stop-finder --template-file bus-stop-finder.yaml \
  --s3-bucket <your-deployment-bucket> \
  --capabilities CAPABILITY_IAM --parameter-overrides LtaApiKey=<lta-datamall-key>
aws cloudformation describe-stacks --stack-name bus-stop-finder --query 'Stacks[0].Outputs'
```

Open the address in the `AppUrl` output.

| Parameter | Empty (default) | Set |
|---|---|---|
| `ExistingDistributionId` | Creates a distribution with the `/api/*` behavior | The distribution is **not modified**. Output `CloudFrontSetup` lists what to add by hand |
| `ExistingBucketName` | Creates a private bucket | Uses it and never edits its policy. With a new distribution, add output `BucketPolicyStatement` to the policy |
| `ExistingKeyParameterName` | Creates `/bus-stop-finder/<stack>/api-key` with a random value | Reads that SecureString |
| `DeployPage` | `true`: uploads the page | `false`: skips the upload |
| `RotationNonce` | `1` | Change it to rotate the API key |
| `OneMapParameterPrefix` | Place search and OneMap journey planning are off | Turns it on, using the login in `<prefix>-email` and `<prefix>-password` |

The stack owns `bus/index.html` and the icon in the bucket, so deleting the stack deletes them.

### Option 3: Deploy on every GitHub push

`pipeline.yaml` creates a CodePipeline, CodeBuild project, artifact bucket and IAM roles. A push to `main` on GitHub builds the template and deploys the app stack.

First-time setup:

1. Store the LTA key as a SecureString in Parameter Store, named `/bus-stop-finder/lta-api-key`.
2. In the AWS console, under Developer Tools > Settings > Connections, create a GitHub connection with access to this repository. Wait until its status is **Available**.
3. Deploy the pipeline, naming the connection:
   ```bash
   aws cloudformation deploy --stack-name bus-stop-finder-pipeline --template-file pipeline.yaml \
     --capabilities CAPABILITY_IAM \
     --parameter-overrides GitHubConnectionArn=<connection-arn> GitHubRepo=<owner>/sg-transport
   ```
   The app stack creates a CloudFront distribution and S3 bucket. To reuse your own, add `ExistingDistributionId=<distribution-id>`, `ExistingBucketName=<bucket>` or both, as in option 2.

   Without `ExistingDistributionId`, the pipeline's CloudFormation role is allowed to manage CloudFront distributions in your account. With it, the role gets no such permission.

To release, push to `main`. Watch the run with `aws codepipeline get-pipeline-state --name bus-stop-finder-pipeline`.

Parameter values are stored in the pipeline stack, so redeploying `pipeline.yaml` without overrides keeps them. A change to `pipeline.yaml` itself is **not** applied by the pipeline: redeploy that stack by hand.

Anyone who can push to `main` can deploy to your AWS account, so protect the GitHub account with two-factor authentication.

### Place search

This login also turns on OneMap journey planning.

1. Register a free [OneMap account](https://www.onemap.gov.sg/apidocs/register).
2. In Parameter Store, create two SecureStrings: `/bus-stop-finder/onemap-email` and `/bus-stop-finder/onemap-password`.
3. Set the parameter `OneMapParameterPrefix=/bus-stop-finder/onemap` on the app stack (option 2) or the pipeline stack (option 3), then deploy.

For option 1, put `ONEMAP_EMAIL` and `ONEMAP_PASSWORD` in `.env` instead.

The Lambda reads the login when it needs a new token, so the password is not in the template or the Lambda environment.

### API key

The API Gateway key is a random SecureString at `/bus-stop-finder/<stack>/api-key`. The LTA key is a separate secret that ends up only in the Lambda environment. Neither belongs in this repo.

To rotate the API key:

1. Set a new `RotationNonce` on the pipeline stack, with `AllowRotation=true`, and release.
2. With an existing distribution, copy the new key into the `x-api-key` origin header yourself. Until then, `/api/*` returns 403.
3. Set `AllowRotation` back to `false`.

### Limits

- There is no user login. Add one before sharing your deployment widely.
- The rate limits are sized for about one household, and everyone using a deployment shares them. To serve more people, raise `UsagePlan` and the stage `MethodSettings` in `build/template.tpl.yaml`, then run `python3 build/build.py`.
- iOS 16.4 or later is needed on iPhone.

### Troubleshooting the web app

| Symptom | Cause and fix |
|---|---|
| A push to `main` does not deploy | The AWS Connector for GitHub app must be **installed** on the repository, not only authorized. Install it, then use a connection that selects that installation |
| `/api/*` returns 403 | The API only answers the app's own page. If the app itself gets 403, the CloudFront origin header may hold an old key |
| Stack hangs on a custom resource | Inline custom resource code needs `import cfnresponse` on its own line |
| `API Key already exists` | Key values must be unique per account and Region |
| Page change not visible | CloudFront caches for up to a day. Invalidate `/bus/index.html` |
| New route returns "Missing Authentication Token" | Run `python3 build/build.py` and redeploy, so a new API deployment is created |

## School finder

`school-finder.html` is a separate page, at `/bus/school-finder.html` beside the web app. Choose primary, secondary or tertiary (JCs with Millennia Institute, polytechnics, or both) and type a postal code or address. It lists the nearest schools of that type, on a map and with the time to each by bus and train, or by car.

- **Travel times** are for leaving at the time and date you set: 6:45 AM next Wednesday unless you change them. They come from OneMap's timetables, or from our own planner (marked ~) when there is no OneMap login. They are kept in the browser for two weeks.
- **Driving:** choose Drive under Getting there for OneMap's driving time and road distance. OneMap takes no departure time for driving, so allow more for morning traffic. Each school has a link that opens Google Maps with the traffic now. Driving needs the OneMap login, as our own planner knows only buses and trains.
- **Each school** shows its journey, website, phone, email, type, mother tongue languages, special programmes and CCAs. Eight are shown for each level, and **Show more** adds eight.
- **Distances** are straight lines to a map point. They are not MOE's home-school distance for Primary 1 registration, which goes by the school's boundary, so the page gives no 1 km or 2 km verdict and links to [OneMap School Query](https://www.onemap.gov.sg/school) for it.
- **Cut-offs and Primary 1 demand** are not included. You add your own, and they stay in your browser. See [docs/school-figures.md](docs/school-figures.md).

### The school list

On AWS the app makes the list itself, so there is nothing to run. A Lambda function (`build/schoolsfn.py`) downloads three of MOE's open lists from data.gov.sg, looks up each postal code with your OneMap login from Parameter Store, and stores `bus/schools.json` in the web bucket. The first deployment starts it, and the list is ready a few minutes later.

It then keeps the list for 30 days (`FRESH`). Deployments and searches leave a fresh list alone. The first search after that has it made again in the background, asking OneMap only about new postal codes. MOE usually updates its lists in January. If data.gov.sg or OneMap can't be reached, the old list stays. It needs `OneMapParameterPrefix`, as place search does.

On your own computer, make the list with the same code. `schools.json` is git-ignored:

```bash
uv run tools/update_schools.py      # needs ONEMAP_EMAIL and ONEMAP_PASSWORD in .env
```

The list leaves out principals' and vice-principals' names. The five polytechnics are not in MOE's lists, so their address and website are in the code. If the page still says that the list isn't ready, look at the SchoolsFunction log in CloudWatch.

### Running and deploying it

`python3 local_server.py` serves it too, at `http://localhost:8000/bus/school-finder.html`. On AWS it is deployed with the web app, and the stack output `SchoolFinderUrl` has its address. If you use the pipeline, redeploy `pipeline.yaml` once, so that later releases also clear this page from CloudFront's cache.

A new search makes 2 requests to the API, or 3 for tertiary: one for the address and one for each level shown (`GET /commutes`). OneMap gets one for each school. Your deployment's limit of 500 requests a day covers both pages.

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## License

This project is licensed under the MIT License.

## Acknowledgments

- Schools, their CCAs and MOE programmes from [School Directory and Information](https://data.gov.sg/collections/457/view) by the Ministry of Education on data.gov.sg, under the [Singapore Open Data Licence](https://data.gov.sg/open-data-licence)
- Data provided by [LTA DataMall](https://datamall.lta.gov.sg/)
- MRT and LRT lines from the LTA DataMall train timetable (GTFS Schedule)
- MRT and LRT station locations and exits from [LTA MRT Station Exit](https://data.gov.sg/datasets/d_b39d3a0871985372d7e1637193335da5/view) on data.gov.sg, under the [Singapore Open Data Licence](https://data.gov.sg/open-data-licence)
- Address search and the OneMap journey planner by [OneMap](https://www.onemap.gov.sg/), Singapore Land Authority
- Maps © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, shown with [Leaflet](https://leafletjs.com/)
- Built with Python and the LTA DataMall API
