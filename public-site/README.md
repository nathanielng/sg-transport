# The public site

A copy of the web app and the school finder on GitHub Pages, for anyone to use: <https://nathanielng.github.io/sg-transport/>. The project page stays at that address, and the apps are at `bus/index.html` and `bus/school-finder.html`.

GitHub Pages only serves files, so there is no API behind these pages and no key in them. `api.js` answers the pages' `/api/...` requests in the browser instead.

| | Without keys | With the visitor's OneMap login |
|---|---|---|
| Bus stops, bus services and their routes, first and last buses, the MRT map | Yes | Yes |
| How often each bus comes at this time of day | Yes | Yes |
| Journeys and school travel times | Our planner's estimates | OneMap's too, by timetable and with fares |
| Schools near a station, a bus stop or your location | Yes | Yes |
| Postal code and address search, driving times | No | Yes |
| Live arrivals, bus positions, crowd levels, service alerts | No | No |

## Why there are no live times

A page may only read answers from another site that allows it (CORS).

- **OneMap** allows it, for its login too.
- **LTA DataMall** does not, so an LTA key can't work in a public page. The page says so and doesn't ask for one. It explains how to get a key and run the app on your own computer.

Both come from the notes of [another public app](https://github.com/kevinyuyh/interchange-decider), and OneMap's own examples are for JavaScript. Neither has been tried from this site yet. To check LTA yourself, paste this in the browser's console on any page. No key is needed: an error that mentions CORS means that LTA refuses pages, and `401` that it answers them.

```js
fetch("https://datamall2.mytransport.sg/ltaodataservice/BusStops", { headers: { AccountKey: "none" } }).then((r) => console.log(r.status))
```

## Where a visitor's login goes

- It goes from their browser straight to `www.onemap.gov.sg`, which answers with a token for three days. The password isn't kept.
- The token is in one variable inside `api.js`. It isn't in `localStorage`, `sessionStorage`, cookies, the address or the console, and it isn't within reach of the page's other scripts. Closing or reloading the page loses it, and so does going from one finder to the other.
- Visitors who would rather not type their password here can paste a token.
- Each page has a content security policy. Only scripts from this site run, so Leaflet is a copy in `leaflet/`, and PDF.js, if the school finder uses it, is fetched when the site is made and checked against a fixed hash. Requests go to this site and OneMap only. Map pictures come from OpenStreetMap.
- The login form stays away when another page holds this one, in a frame or as the window that opened it.

What this can't guard against: browser extensions, a browser that offers to save the password, and someone who can push to this repo.

## Setting it up

Once, in the repository's settings on GitHub:

1. **Settings > Secrets and variables > Actions:** add `LTA_API_KEY`, `ONEMAP_EMAIL` and `ONEMAP_PASSWORD`. They are for making the lists of stops and schools. Without them the site has no stops, or no schools.
2. **Settings > Pages > Source:** choose **GitHub Actions**. Until then the site stays as it was, and the workflow's last step fails.

After that `.github/workflows/pages.yml` publishes on every push to `main`, and every Sunday. To run it now, choose **Actions > Public site > Run workflow**. LTA's lists are fetched again when they are a week old, and MOE's when they are 30 days old. In between, the ones on the site are used again. GitHub pauses the weekly run after 60 days without a commit.

## Files

| Path | What it is |
|---|---|
| `build.py` | Puts the site together. `PATCHES` lists every line where the pages differ from the AWS site's; the build stops when one no longer fits |
| `data.py` | Makes the lists of stops, services and schools, with your keys, and fetches PDF.js |
| `api.js` | Answers `/api/...` in the browser, and keeps the visitor's token |
| `planner.js` | `plan_own` of `shared/app.py` in JavaScript |
| `keys.js`, `public.css` | The note under the header and the Keys window |
| `leaflet/` | Leaflet 1.9.4 (BSD 2-Clause) |

To see it on your computer:

```bash
uv run public-site/data.py            # needs the three keys in .env
python3 public-site/build.py
python3 -m http.server -d _site 8080  # then open http://localhost:8080/bus/index.html
```

`tests/test_public_site.py` asks `api.js` and `shared/app.py` the same questions and expects the same answers, so a change to the planner in one shows up until the other has it too.

## Credits

Bus stops, services and routes contain information from [LTA DataMall](https://datamall.lta.gov.sg/), and schools from [data.gov.sg](https://data.gov.sg/collections/457/view), both under the [Singapore Open Data Licence](https://data.gov.sg/open-data-licence). The pages show this notice with the date. MOE's cut-off figures are not included.
