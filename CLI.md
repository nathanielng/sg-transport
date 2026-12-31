# Command-line tool (`sg_transport.py`)

Singapore's buses and trains from the command line: stops, live arrivals, bus services and where their buses are, crowds, alerts and journeys. It runs the same code as the web app (`shared/app.py`), so both give the same answers. To give these to an AI assistant instead, see the [MCP server](mcp-server/).

### Features

- **Everything the web app's API answers**: see [Commands](#commands)
- **JSON output**: add `--json` to any command
- **Real-Time Bus Arrivals**: Check arrival times for buses at any bus stop
- **Automatic Location Detection**: Uses IP geolocation or advanced GPS/WiFi triangulation
- **Caching**: Keeps LTA's lists of stops, routes and services for 24 hours, shared with `local_server.py`
- **Flexible Search Options**: Search by bus stop code, coordinates, or current location
- **Error Handling**: API key validation and comprehensive error handling
- **Efficient Pagination**: Fetches all 5000+ bus stops from Singapore

## Prerequisites

- Python 3.11 or higher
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

For postal codes, addresses, place names and OneMap's journey planner, add a [OneMap](https://www.onemap.gov.sg/apidocs/register) login too, as `ONEMAP_EMAIL` and `ONEMAP_PASSWORD`.

## Commands

| Command | What it shows |
|---|---|
| `search <text>` | Bus services, stations, stops and (with OneMap) places that match |
| `arrivals <stop code> [--service 123]` | The next three buses of each service, how full they are and what kind |
| `stop <stop code>` | A stop's name, road and position |
| `nearby [--at <place>] [--radius 0.5]` | Bus stops near a place, or near you (also `--lat` and `--lon`, or `--gps`) |
| `bus <number>` | A service's stops, in order, for each direction |
| `buses <number> [--direction 1]` | Where its buses are now |
| `firstlast <stop code>` | First and last buses on weekdays, Saturdays and Sundays |
| `route <from> <to>` | Journeys, leaving now |
| `crowd <line>` | How busy a line's stations are: `NS`, `EW`, `NE`, `CC`, `DT`, `TE`, `BP`, `SK`, `PG`, or the line's name |
| `alerts` | Train disruptions, and train and bus notices |

```bash
python sg_transport.py search "toa payoh"
python sg_transport.py arrivals 13011
python sg_transport.py buses 123
python sg_transport.py route Bishan "Changi Airport"
python sg_transport.py route 238801 83139 --mode bus --walk 400 --planner both
python sg_transport.py crowd NS --json
```

Every command also takes `--json`, `--no-cache` (fetch LTA's lists again) and `--debug`. `python sg_transport.py route --help` shows a command's own options. Results go to stdout and messages to stderr. The exit code is 0 when it worked and 1 when it didn't.

**Places**, for `route` and `nearby --at`, are a station name or code (`Bishan`, `NS17`), a bus stop code or name, `lat,lon`, or, with a OneMap login, a postal code, address or place name. The first line of the result says which place was understood.

**Planners**, for `route --planner`: `onemap` has timetables and fares; `own` is this project's, with estimated times; `both` puts the two in one list; and `auto`, the default, is OneMap when its login is set, or ours. The README explains [how they differ](README.md#journey-planning).

## The older options

These came before the commands, and still work as they did.

### Check Bus Arrivals at a Specific Stop

Get real-time arrival times for all buses at a bus stop:

```bash
# Check arrivals at bus stop 13011
python sg_transport.py --bus-stop 13011

# Or use the short form
python sg_transport.py -b 13011
```

### Find Nearby Bus Stops

#### Auto-detect Location (IP-based)

```bash
# Find stops within 500m of your current location
python sg_transport.py

# Find stops within 1km radius
python sg_transport.py --radius 1.0
```

#### Use Advanced GPS Detection

For better location accuracy using WiFi/cell tower triangulation:

```bash
# First install geocoder
uv pip install geocoder

# Then use the --gps flag
python sg_transport.py --gps

# Combine with custom radius
python sg_transport.py --gps --radius 1.0
```

#### Use Specific Coordinates

```bash
# Marina Bay Sands area
python sg_transport.py --lat 1.2834 --lon 103.8607

# With custom radius
python sg_transport.py --lat 1.2834 --lon 103.8607 --radius 0.3
```

#### Force Fresh Data

```bash
# Bypass cache and fetch fresh data from API
python sg_transport.py --no-cache
```

### Search for Bus Stops

#### Search by Bus Stop Code

```bash
# Get detailed information about a specific bus stop
python sg_transport.py --search-stop 13011
```

#### Search by Road Name

```bash
# Find all bus stops on a road (case-insensitive partial match)
python sg_transport.py --search-road "Orchard"
python sg_transport.py --search-road "Toa Payoh"
```

### All of them

| Option | What it does |
|---|---|
| `--bus-stop`, `-b` | Arrivals at a stop |
| `--search-stop`, `-s` | A stop's details |
| `--search-road`, `-r` | Stops on roads with this in their name |
| `--lat`, `--lon` | Stops near these coordinates |
| `--radius` | In kilometres (default: 0.5) |
| `--gps` | More accurate location detection (needs `geocoder`) |
| `--no-cache` | Fetch LTA's lists again |
| `--debug` | Show debug logging |

With none of the first four, it shows the stops near your current location.

### Programmatic Usage

```python
from sg_transport import (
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

# Everything the commands use, as short dictionaries
import transport_core
transport = transport_core.load_local()
journeys = transport.journey("Bishan", "Changi Airport")

# Process the data yourself
for stop in nearby:
    print(f"{stop['BusStopCode']}: {stop['RoadName']} - {stop['Distance']}m away")
```

### Caching Behavior

- LTA's lists of stops, routes and services are kept in the temp folder (`bus-stop-finder-*.json`) for 24 hours, and shared with `local_server.py` and the local MCP server
- Finding stops needs only the first list (about 11 calls to LTA). Bus routes, first and last buses and our journey planner need the routes too (about 88 calls in all), so the first of those in a day takes some seconds
- Live arrivals, positions, crowds and alerts are always asked for afresh
- `--no-cache`, or `use_cache=False`, fetches the lists again. If LTA does not answer, the old ones are kept

Earlier versions kept the stops in `data/bus_stops_cache.json`. That file is no longer used, and you can delete it.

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

## Notes

- The API requires an AccountKey (lowercase 'a') in the header for authentication
- The Haversine formula provides accurate distance calculations for nearby locations
- Load indicators help you decide which bus to board based on available space

## Troubleshooting

### API Key Issues

If you get authentication errors:
1. Verify your API key is correct in `.env`
2. Check that the key is active on the LTA DataMall portal
3. Ensure there are no extra spaces or quotes around the key

### Location Detection Issues

If location detection fails, Marina Bay Sands is used, with a warning:
- Try using `--gps` flag for better accuracy
- Manually specify coordinates with `--lat` and `--lon`
- Check your internet connection
- VPNs may affect IP-based location detection

### Cache Issues

If you're seeing stale data:
- Use `--no-cache` flag to force fresh data
- Delete the `bus-stop-finder-*.json` files in your temp folder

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
