# Bus Stop Finder

Find Singapore bus stops and check live bus arrivals, using the LTA DataMall API. This repo has two parts:

- **Web app** (AWS): a mobile-friendly page and a serverless API. See [Web app](#web-app-aws).
- **`bus_stop_finder.py`**: a command-line tool that runs locally. See [CLI.md](CLI.md).

**This GitHub repository is the source of truth.** A push to `main` deploys the web app.

## Web app (AWS)

| Favorites | Nearby | Map |
|:---:|:---:|:---:|
| <img src="docs/screenshots/favorites.png" width="260" alt="Favorites tab with stops grouped by distance and live arrival times"> | <img src="docs/screenshots/nearby.png" width="260" alt="Nearby tab with favorite stops listed first"> | <img src="docs/screenshots/map.png" width="260" alt="Map tab with a stop popup showing arrivals"> |

| Search by name | Search by postal code |
|:---:|:---:|
| <img src="docs/screenshots/search.png" width="260" alt="Search results with matching places and bus stops"> | <img src="docs/screenshots/postcode.png" width="260" alt="Bus stops within 500 m of a postal code"> |

*Screenshots use public stops around Orchard Road.*

- A search box at the top finds stops by road name, description or code, matching both short and full forms ("Bt Timah" or "Bukit Timah"). The short forms are listed in `ABBR` in `build/app.py`
- The same box takes a postal code, address or place name, and lists the stops within 500 m of it (needs a [OneMap](https://www.onemap.gov.sg/apidocs/) login, see below)
- **Favorites** tab: stops within 250 m of each other are grouped, nearest group first. Tap a name to rename it; removal can be undone
- **Nearby** tab: stops within 500 m of you, with your favorites in their own section
- **Map** tab: pins for nearby stops, plus amber star pins for all your favorites. Tap a pin for arrivals and to add or remove a favorite. After moving the map, **Search this area** shows up to 10 stops nearest its centre (within 1 km)
- Favorites and the light/dark theme stay in the browser's `localStorage`
- Has an iPhone home screen icon

### How it works

```
Browser
  |  https://<your-domain>/bus/index.html    static page
  |  https://<your-domain>/api/...           same domain, no key in the page
  v
CloudFront
  |-- default behavior --> S3 bucket
  |-- /api/*           --> rejects calls from other sites, strips "/api",
                           adds the x-api-key header
                           v
                         API Gateway (stage "prod", API key required)
                           v
                         Lambda (Python 3.12) --> LTA DataMall (stops, arrivals)
                                              --> OneMap (postal codes, addresses)
```

CloudFront adds the API key on the server side, so the browser never sees it and no CORS is needed.

| Route | Purpose |
|---|---|
| `GET /nearby?lat=&lon=&radius=` | Stops within `radius` km (0.1 to 5, default 0.5), nearest first |
| `GET /stop?code=` | One stop by code |
| `GET /arrival?busStopCode=` | Live arrivals |
| `GET /places?q=` | Up to 3 places matching a postal code or address (OneMap) |
| `GET /search?q=` | Up to 30 stops matching road name, description or code |

The Lambda caches the full stop list in `/tmp` for 24 hours. The first call after a deploy or a long idle period can exceed the 15 s timeout and return 502; retrying works.

### Files

| Path | What it is |
|---|---|
| `bus-index.html` | The web page |
| `build/app.py` | API Lambda code |
| `build/keyfn.py` | Custom resource: creates or reads the API key in Parameter Store |
| `build/pagefn.py` | Custom resource: uploads the page and icon to S3 |
| `build/template.tpl.yaml` | Template source, with placeholders |
| `build/build.py` | Inlines the code, page and icon into the template |
| `build/apple-touch-icon.png`, `build/icon.svg` | Home screen icon and its source |
| `bus-stop-finder.yaml` | **Generated** app template. Do not edit by hand |
| `pipeline.yaml` | Deployment pipeline |

After changing the page or anything in `build/`, run `python3 build/build.py` and commit the regenerated `bus-stop-finder.yaml`.

### Deploy directly with CloudFormation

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
| `OneMapParameterPrefix` | Place search is off | Turns it on, using the login in `<prefix>-email` and `<prefix>-password` |

The stack owns `bus/index.html` and the icon in the bucket, so deleting the stack deletes them.

### Pipeline

`pipeline.yaml` creates a CodePipeline, CodeBuild project, artifact bucket and IAM roles. A push to `main` on GitHub builds the template and deploys the app stack.

First-time setup:

1. Store the LTA key as a SecureString in Parameter Store, named `/bus-stop-finder/lta-api-key`.
2. In the AWS console, under Developer Tools > Settings > Connections, create a GitHub connection with access to this repository. Wait until its status is **Available**.
3. Deploy the pipeline, naming the connection and your existing distribution and bucket:
   ```bash
   aws cloudformation deploy --stack-name bus-stop-finder-pipeline --template-file pipeline.yaml \
     --capabilities CAPABILITY_IAM \
     --parameter-overrides GitHubConnectionArn=<connection-arn> \
       ExistingDistributionId=<distribution-id> ExistingBucketName=<bucket>
   ```
   The pipeline's CloudFormation role has no CloudFront permissions. If you leave `ExistingDistributionId` empty, add them first. If you fork the repository, also set `GitHubRepo`.

To release, push to `main`. Watch the run with `aws codepipeline get-pipeline-state --name bus-stop-finder-pipeline`.

Parameter values are stored in the pipeline stack, so redeploying `pipeline.yaml` without overrides keeps them. A change to `pipeline.yaml` itself is **not** applied by the pipeline: redeploy that stack by hand.

Anyone who can push to `main` can deploy to your AWS account, so protect the GitHub account with two-factor authentication.

### Place search

1. Register a free [OneMap account](https://www.onemap.gov.sg/apidocs/register).
2. In Parameter Store, create two SecureStrings: `/bus-stop-finder/onemap-email` and `/bus-stop-finder/onemap-password`.
3. Set `OneMapParameterPrefix=/bus-stop-finder/onemap` on the pipeline stack, then release.

The Lambda reads the login when it needs a new token, so the password is not in the template or the Lambda environment.

### API key

The API Gateway key is a random SecureString at `/bus-stop-finder/<stack>/api-key`. The LTA key is a separate secret that ends up only in the Lambda environment. Neither belongs in this repo.

To rotate the API key:

1. Set a new `RotationNonce` on the pipeline stack, with `AllowRotation=true`, and release.
2. With an existing distribution, copy the new key into the `x-api-key` origin header yourself. Until then, `/api/*` returns 403.
3. Set `AllowRotation` back to `false`.

### Limits and security

- The page and `/api/*` are public. There is no login.
- The CloudFront function on `/api/*` rejects requests that the browser does not mark `Sec-Fetch-Site: same-origin`. This blocks other websites and plain scripts, but a script can fake the header. To test with `curl`, add `-H 'Sec-Fetch-Site: same-origin'`. With an existing distribution, add this check to your function yourself; the code is in `build/template.tpl.yaml`. Browsers that do not send the header (iOS before 16.4) are blocked.
- The usage plan allows 2 requests/s, burst 3 and 500 requests/day in total. Abuse can use up the quota but not run up a large bill.
- There is no WAF.

### Troubleshooting the web app

| Symptom | Cause and fix |
|---|---|
| A push to `main` does not deploy | The AWS Connector for GitHub app must be **installed** on the repository, not only authorized. Install it, then use a connection that selects that installation |
| `/api/*` returns 403 | Either the request is not same-origin (see [Limits and security](#limits-and-security)), or the CloudFront origin header holds an old key |
| Stack hangs on a custom resource | Inline custom resource code needs `import cfnresponse` on its own line |
| `API Key already exists` | Key values must be unique per account and Region |
| Page change not visible | CloudFront caches for up to a day. Invalidate `/bus/index.html` |
| New route returns "Missing Authentication Token" | Run `python3 build/build.py` and redeploy, so a new API deployment is created |

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## License

This project is licensed under the MIT License.

## Acknowledgments

- Data provided by [LTA DataMall](https://datamall.lta.gov.sg/)
- Address search by [OneMap](https://www.onemap.gov.sg/), Singapore Land Authority
- Maps © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors, shown with [Leaflet](https://leafletjs.com/)
- Built with Python and the LTA DataMall API
