# Bus Stop Finder

Find Singapore bus stops and check live bus arrivals, using the LTA DataMall API. This repo has two parts:

- **Web app** (AWS): a mobile-friendly page and a serverless API. See [Web app](#web-app-aws).
- **`bus_stop_finder.py`**: a command-line tool that runs locally. See [CLI Tool](#cli-tool).

**This GitHub repository is the source of truth.** Make changes here. CodeCommit only receives copies, to trigger deployments.

## Web app (AWS)

- Finds stops near you (browser geolocation), as a list or a Leaflet map
- Searches stops by road name, description or code, including short forms such as "C'wealth"
- Keeps favorite stops and the light/dark theme in the browser's `localStorage`
- Shows live arrivals
- Has an iPhone home screen icon

### How it works

```
Browser
  |  https://<your-domain>/bus/index.html    static page
  |  https://<your-domain>/api/...           same domain, no key in the page
  v
CloudFront
  |-- default behavior --> S3 bucket
  |-- /api/*           --> strips "/api", adds the x-api-key header
                           v
                         API Gateway (stage "prod", API key required)
                           v
                         Lambda (Python 3.12) --> LTA DataMall
```

CloudFront adds the API key on the server side, so the browser never sees it and no CORS is needed.

| Route | Purpose |
|---|---|
| `GET /nearby?lat=&lon=&radius=` | Stops within `radius` km (0.1 to 5, default 0.5), nearest first |
| `GET /stop?code=` | One stop by code |
| `GET /arrival?busStopCode=` | Live arrivals |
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

The generated template is self-contained. With the defaults, it creates everything, including the CloudFront distribution:

```bash
aws cloudformation deploy --stack-name bus-stop-finder --template-file bus-stop-finder.yaml \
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

The stack owns `bus/index.html` and the icon in the bucket, so deleting the stack deletes them.

### Pipeline

`pipeline.yaml` creates a CodeCommit repository, CodePipeline, CodeBuild project, artifact bucket and IAM roles. A push to `main` in CodeCommit builds the template and deploys the app stack.

First-time setup:

1. Store the LTA key as a SecureString in Parameter Store, named `/bus-stop-finder/lta-api-key`.
2. Deploy the pipeline, naming your existing distribution and bucket:
   ```bash
   aws cloudformation deploy --stack-name bus-stop-finder-pipeline --template-file pipeline.yaml \
     --capabilities CAPABILITY_IAM \
     --parameter-overrides ExistingDistributionId=<distribution-id> ExistingBucketName=<bucket>
   ```
   The pipeline's CloudFormation role has no CloudFront permissions. If you leave `ExistingDistributionId` empty, add them first.
3. Add the CodeCommit remote:
   ```bash
   git remote add codecommit https://git-codecommit.<region>.amazonaws.com/v1/repos/bus-stop-finder
   git config credential.https://git-codecommit.<region>.amazonaws.com.helper ''
   git config --add credential.https://git-codecommit.<region>.amazonaws.com.helper '!aws codecommit credential-helper $@'
   git config credential.https://git-codecommit.<region>.amazonaws.com.UseHttpPath true
   ```

To release, push to GitHub first, then deploy:

```bash
git push origin main
git push codecommit main
```

If CodeCommit holds commits that GitHub does not, the second push is rejected. Check them before overwriting with `git push --force codecommit main`.

Parameter values are stored in the pipeline stack, so redeploying `pipeline.yaml` without overrides keeps them.

### API key

The API Gateway key is a random SecureString at `/bus-stop-finder/<stack>/api-key`. The LTA key is a separate secret that ends up only in the Lambda environment. Neither belongs in this repo.

To rotate the API key:

1. Set a new `RotationNonce` on the pipeline stack, with `AllowRotation=true`, and release.
2. With an existing distribution, copy the new key into the `x-api-key` origin header yourself. Until then, `/api/*` returns 403.
3. Set `AllowRotation` back to `false`.

### Limits and security

- The page and `/api/*` are public. There is no login.
- The usage plan allows 2 requests/s, burst 3 and 500 requests/day in total. Abuse can use up the quota but not run up a large bill.
- There is no WAF.

### Troubleshooting the web app

| Symptom | Cause and fix |
|---|---|
| `/api/*` returns 403 | The CloudFront origin header holds an old key. Copy in the current one |
| Stack hangs on a custom resource | Inline custom resource code needs `import cfnresponse` on its own line |
| `API Key already exists` | Key values must be unique per account and Region |
| Page change not visible | CloudFront caches for up to a day. Invalidate `/bus/index.html` |
| New route returns "Missing Authentication Token" | Run `python3 build/build.py` and redeploy, so a new API deployment is created |

---

## CLI Tool

A comprehensive command-line tool for finding bus stops and checking real-time bus arrivals in Singapore.

### Features

- **Real-Time Bus Arrivals**: Check arrival times for buses at any bus stop
- **Automatic Location Detection**: Uses IP geolocation or advanced GPS/WiFi triangulation
- **Smart Caching**: Caches bus stop data for 24 hours to reduce API calls
- **Flexible Search Options**: Search by bus stop code, coordinates, or current location
- **Error Handling**: API key validation and comprehensive error handling
- **Efficient Pagination**: Fetches all 5000+ bus stops from Singapore

## Prerequisites

- Python 3.8 or higher
- [uv](https://docs.astral.sh/uv/) - Fast Python package installer (recommended)
- LTA DataMall API key

## Installation

### 1. Install uv (if not already installed)

```bash
# macOS/Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# Or using Homebrew
brew install uv

# Or using pip
pip install uv
```

For other installation methods, see [uv installation guide](https://docs.astral.sh/uv/getting-started/installation/).

### 2. Clone or Download the Repository

```bash
git clone https://github.com/nathanielng/sg-transport.git
cd sg-transport
```

### 3. Install Dependencies

```bash
# Install required dependencies using uv
uv pip install -r requirements.txt

# Optional: Install geocoder for advanced GPS detection
uv pip install geocoder
```

Alternatively, you can use uv's sync feature:

```bash
# Create a virtual environment and install dependencies
uv venv
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
uv pip install -r requirements.txt
```

### 4. Get an LTA DataMall API Key

1. Register at [LTA DataMall](https://datamall.lta.gov.sg/content/datamall/en/request-for-api.html)
2. Request an API key (AccountKey)
3. Wait for approval (usually within 1-2 business days)

### 5. Configure Environment Variables

```bash
# Copy the example file
cp .env.example .env

# Edit .env and add your API key
# Use your preferred text editor (nano, vim, code, etc.)
nano .env
```

Add your API key to the `.env` file:
```
LTA_API_KEY=your_actual_api_key_here
```

## Quick Start

After installation, try these commands:

```bash
# Check bus arrivals at a specific stop
python bus_stop_finder.py --bus-stop 13011

# Find bus stops near your current location
python bus_stop_finder.py

# Search for a bus stop by code
python bus_stop_finder.py --search-stop 13011

# Find all stops on a road
python bus_stop_finder.py --search-road "Orchard"
```

## Usage

### Check Bus Arrivals at a Specific Stop

Get real-time arrival times for all buses at a bus stop:

```bash
# Check arrivals at bus stop 13011
python bus_stop_finder.py --bus-stop 13011

# Or use the short form
python bus_stop_finder.py -b 13011
```

**Output:**
```
Bus Stop: 13011
Bus      Next Bus     Load               2nd Bus      3rd Bus     
Bus 14   2 min        🟢 Seats           8 min        15 min      
Bus 16   Arriving     🟡 Standing        12 min       N/A         
Bus 175  5 min        🔴 Limited         18 min       25 min      

Legend: 🟢 Seats Available | 🟡 Standing Available | 🔴 Limited Standing
```

### Find Nearby Bus Stops

#### Auto-detect Location (IP-based)

```bash
# Find stops within 500m of your current location
python bus_stop_finder.py

# Find stops within 1km radius
python bus_stop_finder.py --radius 1.0
```

#### Use Advanced GPS Detection

For better location accuracy using WiFi/cell tower triangulation:

```bash
# First install geocoder
uv pip install geocoder

# Then use the --gps flag
python bus_stop_finder.py --gps

# Combine with custom radius
python bus_stop_finder.py --gps --radius 1.0
```

#### Use Specific Coordinates

```bash
# Marina Bay Sands area
python bus_stop_finder.py --lat 1.2834 --lon 103.8607

# With custom radius
python bus_stop_finder.py --lat 1.2834 --lon 103.8607 --radius 0.3
```

#### Force Fresh Data

```bash
# Bypass cache and fetch fresh data from API
python bus_stop_finder.py --no-cache
```

### Search for Bus Stops

#### Search by Bus Stop Code

```bash
# Get detailed information about a specific bus stop
python bus_stop_finder.py --search-stop 13011
```

#### Search by Road Name

```bash
# Find all bus stops on a road (case-insensitive partial match)
python bus_stop_finder.py --search-road "Orchard"
python bus_stop_finder.py --search-road "Toa Payoh"
```

### Command Line Options

```
usage: bus_stop_finder.py [-h] [--bus-stop BUS_STOP] [--search-stop SEARCH_STOP]
                          [--search-road SEARCH_ROAD] [--lat LAT] [--lon LON]
                          [--radius RADIUS] [--no-cache] [--gps]

Find nearby bus stops in Singapore

optional arguments:
  -h, --help            show this help message and exit
  --bus-stop BUS_STOP, -b BUS_STOP
                        Bus stop code to check arrivals (e.g., 13011)
  --search-stop SEARCH_STOP, -s SEARCH_STOP
                        Search for bus stop details by code (e.g., 13011)
  --search-road SEARCH_ROAD, -r SEARCH_ROAD
                        Search for bus stops by road name (e.g., "Orchard Road")
  --lat LAT             Latitude of the location
  --lon LON             Longitude of the location
  --radius RADIUS       Search radius in kilometers (default: 0.5)
  --no-cache            Force fetch fresh data from API instead of using cache
  --gps                 Use advanced GPS/WiFi triangulation for better location
                        accuracy (requires geocoder library)

Examples:
  bus_stop_finder.py                           # Use current location (IP-based)
  bus_stop_finder.py --bus-stop 13011          # Check arrivals at stop 13011
  bus_stop_finder.py --search-stop 13011       # Show details for stop 13011
  bus_stop_finder.py --search-road "Orchard"   # Find all stops on Orchard Road
  bus_stop_finder.py --lat 1.2834 --lon 103.8607  # Use specific coordinates
  bus_stop_finder.py --radius 1.0              # Search within 1km radius
  bus_stop_finder.py --no-cache                # Force fresh data from API
  bus_stop_finder.py --gps                     # Use advanced GPS detection
```

### Programmatic Usage

```python
from bus_stop_finder import (
    find_nearby_bus_stops, 
    display_bus_stops, 
    get_current_location,
    get_gps_location,
    get_bus_stop_by_code,
    get_bus_arrival,
    search_bus_stops_by_road
)

# Option 1: Check bus arrivals at a specific stop
arrival_data = get_bus_arrival("13011")
print(arrival_data)

# Option 2: Search for bus stop details
bus_stop = get_bus_stop_by_code("13011")
if bus_stop:
    print(f"{bus_stop['Description']} on {bus_stop['RoadName']}")

# Option 3: Search by road name
stops = search_bus_stops_by_road("Orchard")
for stop in stops:
    print(f"{stop['BusStopCode']}: {stop['Description']}")

# Option 4: Use auto-detected location (IP-based)
location = get_current_location()
if location:
    latitude, longitude = location
    nearby = find_nearby_bus_stops(latitude, longitude, radius_km=0.5)
    display_bus_stops(nearby)

# Option 5: Use advanced GPS detection
location = get_gps_location()
if location:
    latitude, longitude = location
    nearby = find_nearby_bus_stops(latitude, longitude, radius_km=0.5)

# Option 6: Use specific coordinates
latitude = 1.3521
longitude = 103.8198
nearby = find_nearby_bus_stops(latitude, longitude, radius_km=0.5)

# Option 7: Force refresh cache (bypass 24-hour cache)
nearby = find_nearby_bus_stops(latitude, longitude, radius_km=0.5, use_cache=False)

# Process the data yourself
for stop in nearby:
    print(f"{stop['BusStopCode']}: {stop['RoadName']} - {stop['Distance']}m away")
```

### Caching Behavior

- **First run**: Fetches all ~5000 bus stops from API and saves to `data/bus_stops_cache.json`
- **Subsequent runs**: Uses cached data if less than 24 hours old
- **Cache expiry**: Automatically refreshes cache after 24 hours
- **Manual refresh**: Pass `use_cache=False` to force fresh data

## Location Detection

The script supports multiple location detection methods:

### IP-Based Geolocation (Default)
- **Accuracy**: Approximate, typically accurate to city level
- **Limitations**: May not work correctly behind VPNs or corporate networks
- **Privacy**: Makes a request to `http://ip-api.com/json/` to determine location
- **Fallback**: If detection fails, defaults to Marina Bay Sands coordinates

### Advanced GPS Detection (Optional)
- **Accuracy**: More precise using WiFi/cell tower triangulation
- **Requirements**: Install `geocoder` library (`uv pip install geocoder`)
- **Usage**: Add `--gps` flag
- **Providers**: Uses multiple providers (IP services, Google geolocation, OpenStreetMap)
- **Fallback**: If GPS fails, falls back to IP-based geolocation

For production mobile apps, consider using device GPS instead of these methods.

## Output Formats

### Bus Arrival Display

When checking a specific bus stop (`--bus-stop`):
- Bus service number
- Next bus arrival time (in minutes or "Arriving")
- Load status with visual indicators:
  - 🟢 Seats Available
  - 🟡 Standing Available
  - 🔴 Limited Standing
- Second and third bus arrival times

### Nearby Bus Stops Display

When searching for nearby stops:
- Bus Stop Code (5-digit identifier)
- Road Name
- Description (landmarks near the bus stop)
- Distance in meters (sorted from nearest to farthest)

## Example Outputs

### Bus Arrivals Example

```
2026-01-17 16:30:45 - INFO - Fetching bus arrivals for bus stop: 13011

==========================================================================================
Bus Stop: 13011
==========================================================================================
Bus      Next Bus     Load               2nd Bus      3rd Bus     
------------------------------------------------------------------------------------------
14       2 min        🟢 Seats           8 min        15 min      
16       Arriving     🟡 Standing        12 min       N/A         
36       4 min        🟢 Seats           14 min       24 min      
175      5 min        🔴 Limited         18 min       25 min      
==========================================================================================

Total: 4 bus services
Legend: 🟢 Seats Available | 🟡 Standing Available | 🔴 Limited Standing
```

### Nearby Bus Stops Example

```
2026-01-17 16:30:45 - INFO - Attempting to detect your location...
2026-01-17 16:30:46 - INFO - Location detected: Singapore, Singapore (1.3521, 103.8198)
2026-01-17 16:30:46 - INFO - Using cached bus stops (cached at 2026-01-17 10:15:30)
2026-01-17 16:30:46 - INFO - Searching for bus stops within 0.5km of (1.3521, 103.8198)...
2026-01-17 16:30:46 - INFO - Found 12 bus stops within 0.5km

================================================================================
Code     Road Name                 Description                    Distance (m)
================================================================================
03211    Raffles Blvd             Marina Bay Sands               127         
03212    Raffles Ave              Opp The Ritz-Carlton           243         
03219    Temasek Blvd             Millenia Twr                   318         
================================================================================

Total: 12 bus stops found
```

## Files Generated

- `data/bus_stops_cache.json`: Cached bus stop data (auto-generated)
- Contains timestamp and all bus stop information
- Automatically refreshed every 24 hours
- The `data/` directory is created automatically if it doesn't exist

## API Rate Limits

- LTA DataMall API returns 500 records per call
- Script handles pagination automatically
- Caching reduces API calls significantly
- First run makes ~10-12 API calls to fetch all stops
- Subsequent runs use cache (0 API calls within 24 hours)
- Bus arrival queries make 1 API call per request (not cached)

## Notes

- The API requires an AccountKey (lowercase 'a') in the header for authentication
- Bus stop data is relatively static, so 24-hour caching is reasonable
- Bus arrival data is real-time and not cached
- The Haversine formula provides accurate distance calculations for nearby locations
- Load indicators help you decide which bus to board based on available space

## Troubleshooting

### API Key Issues

If you get authentication errors:
1. Verify your API key is correct in `.env`
2. Check that the key is active on the LTA DataMall portal
3. Ensure there are no extra spaces or quotes around the key

### Location Detection Issues

If location detection fails:
- Try using `--gps` flag for better accuracy
- Manually specify coordinates with `--lat` and `--lon`
- Check your internet connection
- VPNs may affect IP-based location detection

### Cache Issues

If you're seeing stale data:
- Use `--no-cache` flag to force fresh data
- Delete `data/bus_stops_cache.json` manually
- Check file permissions on the `data/` directory

### Import Errors

If you get module import errors:
```bash
# Ensure you're in the correct directory
cd sg-transport

# Reinstall dependencies
uv pip install -r requirements.txt

# If using a virtual environment, ensure it's activated
source .venv/bin/activate  # On Windows: .venv\Scripts\activate
```

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## License

This project is licensed under the MIT License.

## Acknowledgments

- Data provided by [LTA DataMall](https://datamall.lta.gov.sg/)
- Built with Python and the LTA DataMall API
