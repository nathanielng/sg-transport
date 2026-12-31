# School finder

A page of its own, at `/bus/school-finder.html` beside the [bus and train web app](../README.md#web-app). Choose primary, secondary or tertiary (JCs with Millennia Institute, polytechnics, or both) and type a postal code or address. It lists the nearest schools of that type, on a map and with the time to each by bus and train, or by car.

- **Travel times** are for leaving at the time and date you set: 6:45 AM next Wednesday unless you change them. They come from OneMap's timetables, or from our own planner (marked ~) when there is no OneMap login. They are kept in the browser for two weeks.
- **Driving:** choose Drive under Getting there for OneMap's driving time and road distance. OneMap takes no departure time for driving, so allow more for morning traffic. Each school has a link that opens Google Maps with the traffic now. Driving needs the OneMap login, as our own planner knows only buses and trains.
- **Each school** shows its journey, website, phone, email, type, mother tongue languages, special programmes and CCAs. Eight are shown for each level, and **Show more** adds eight.
- **Distances** are straight lines to a map point. They are not MOE's home-school distance for Primary 1 registration, which goes by the school's boundary, so the page gives no 1 km or 2 km verdict and links to [OneMap School Query](https://www.onemap.gov.sg/school) for it.
- **Cut-offs and Primary 1 demand** are not included. You add your own, and they stay in your browser. See [school-figures.md](school-figures.md).

## The school list

On AWS the app makes the list itself, so there is nothing to run. A Lambda function (`schoolsfn.py`) downloads three of MOE's open lists from data.gov.sg, looks up each postal code with your OneMap login from Parameter Store, and stores `bus/schools.json` in the web bucket. The first deployment starts it, and the list is ready a few minutes later.

It then keeps the list for 30 days (`FRESH`). Deployments and searches leave a fresh list alone. The first search after that has it made again in the background, asking OneMap only about new postal codes. MOE usually updates its lists in January. If data.gov.sg or OneMap can't be reached, the old list stays. It needs `OneMapParameterPrefix`, as [place search](../README.md#place-search) does.

On your own computer, make the list with the same code. `schools.json` is git-ignored:

```bash
uv run school-finder/update_schools.py      # needs ONEMAP_EMAIL and ONEMAP_PASSWORD in .env
```

The list leaves out principals' and vice-principals' names. The five polytechnics are not in MOE's lists, so their address and website are in the code. If the page still says that the list isn't ready, look at the SchoolsFunction log in CloudWatch.

## Running and deploying it

`python3 local_server.py`, in the folder above, serves it at `http://localhost:8000/bus/school-finder.html`. On AWS it is [deployed with the web app](../README.md#three-ways-to-run-it), in the same stack, and the stack output `SchoolFinderUrl` has its address.

A new search makes 2 requests to the API, or 3 for tertiary: one for the address and one for each level shown (`GET /commutes`). OneMap gets one for each school. Your deployment's limit of 500 requests a day covers both pages.

It shares the web app's API (`shared/app.py`), and one route is only for this page:

| Route | Purpose |
|---|---|
| `GET /commutes?from=lat,lon&to=lat,lon;lat,lon&leave=2027-01-06T06:45` | The quickest journey to each of up to 16 places, leaving at that time. Also takes `planner` (`onemap` or `own`, default `onemap`) and `walk` (default 900). With `by=drive` it gives driving times and distances from OneMap instead, and needs no `leave` |

## Files

| Path | What it is |
|---|---|
| `school-finder.html` | The page |
| `schoolsfn.py` | The Lambda function that makes the list of schools |
| `update_schools.py` | Makes the list on your own computer, with the same code |
| `school-figures.md` | How to add cut-offs, with the prompt for an AI |
| `tests/` | Its tests, which run with the others: `python3 -m pytest` |

The AWS template, the build script and the pipeline are in [shared](../shared/). After changing `school-finder.html` or `schoolsfn.py`, run `python3 shared/build.py` and commit the regenerated `shared/bus-stop-finder.yaml`.

## Acknowledgments

- Schools, their CCAs and MOE programmes from [School Directory and Information](https://data.gov.sg/collections/457/view) by the Ministry of Education on data.gov.sg, under the [Singapore Open Data Licence](https://data.gov.sg/open-data-licence)
- Map positions, journeys and driving times from [OneMap](https://www.onemap.gov.sg/) by the Singapore Land Authority
