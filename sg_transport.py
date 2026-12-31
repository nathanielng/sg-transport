#!/usr/bin/env python3
"""
Singapore Bus & Train (command line) - Singapore LTA DataMall API Tool

Bus stops, live arrivals, bus services and where their buses are, MRT and LRT crowds and alerts, and journey planning,
from the command line. It runs the same code as the web app (shared/app.py, through transport_core.py), so the two give
the same answers.

Usage:
    python sg_transport.py search "Bishan"                 # bus services, stations, stops and places
    python sg_transport.py arrivals 13011                  # live arrivals at a stop
    python sg_transport.py nearby --at "Orchard"           # stops near a place
    python sg_transport.py bus 123                         # a bus service's stops
    python sg_transport.py buses 123                       # where its buses are now
    python sg_transport.py firstlast 13011                 # first and last buses
    python sg_transport.py route "Bishan" "Changi Airport" # journeys
    python sg_transport.py crowd NS                        # how busy a line's stations are
    python sg_transport.py alerts                          # train and bus notices

Add --json to any of these for output that other programs can read. The older options (--bus-stop, --search-stop,
--search-road, --lat and --lon, --gps) work as before. See CLI.md.

Environment variables (in .env):
    LTA_API_KEY                       your LTA DataMall key (required)
    ONEMAP_EMAIL, ONEMAP_PASSWORD     optional: postal codes, addresses and OneMap's journey planner

Author: Singapore Bus & Train
License: MIT
"""

import argparse
import json
import logging
import os
import sys
from datetime import datetime

import requests
from dotenv import load_dotenv

import transport_core
from transport_core import TransportError

# Load environment variables. Importing this module has no other side effects, so its functions can be reused and tested;
# the key is checked when the tool runs (see main()).
load_dotenv()
LTA_API_KEY = os.getenv('LTA_API_KEY')

DEFAULT_LOCATION = (1.2834, 103.8607)  # Marina Bay Sands, when the location cannot be detected
_transport = None


def require_api_key():
    """Return the LTA key, or exit with a clear message when it is not set."""
    if not LTA_API_KEY:
        sys.exit("LTA_API_KEY not found in environment variables. Please set it in your .env file.")
    logging.info(f"Using API key ending in ...{LTA_API_KEY[-4:]}")
    return LTA_API_KEY


def transport():
    """The code shared with the web app and the MCP servers, loaded when first needed"""
    global _transport
    if _transport is None:
        _transport = transport_core.load_local()
    return _transport


def forget_cached_lists():
    """Have LTA's lists fetched again. The files stay until the new ones are in, in case LTA does not answer."""
    app = transport().app
    for path in (app.CACHE, app.ROUTES_CACHE, app.SERVICES_CACHE):
        if os.path.exists(path):
            os.utime(path, (0, 0))


def get_all_bus_stops(use_cache=True):
    """
    All bus stops, as LTA lists them: from the copy in the temp folder, or from LTA when that is a day old.

    Args:
        use_cache: If False, always fetch fresh data from LTA.
    """
    if not use_cache:
        forget_cached_lists()
    return transport().app.stops()


def get_bus_arrival(bus_stop_code, service_no=None):
    """
    Bus arrival times at a stop, as LTA gives them.

    Args:
        bus_stop_code: The bus stop code to query
        service_no: Optional specific bus service number to filter

    Returns:
        Dictionary containing bus arrival data, or None if error
    """
    try:
        data = transport().api("/arrival", busStopCode=bus_stop_code)
    except TransportError as e:
        logging.error(f"Error fetching bus arrivals: {e}")
        return None
    if service_no:
        key = transport().app.service_key
        data["Services"] = [s for s in data.get("Services", []) if key(s["ServiceNo"]) == key(service_no)]
    return data


def get_bus_stop_by_code(bus_stop_code, use_cache=True):
    """A bus stop by its code: a dictionary, or None if there is no such stop"""
    for stop in get_all_bus_stops(use_cache=use_cache):
        if stop['BusStopCode'] == bus_stop_code:
            return transport().app.view(stop)
    return None


def search_bus_stops_by_road(road_name, use_cache=True):
    """Bus stops whose road name contains road_name (in any case), in order of stop code"""
    wanted = road_name.lower()
    found = [transport().app.view(s) for s in get_all_bus_stops(use_cache=use_cache) if wanted in s['RoadName'].lower()]
    return sorted(found, key=lambda s: s['BusStopCode'])


def find_nearby_bus_stops(latitude, longitude, radius_km=0.5, use_cache=True):
    """
    Bus stops within radius_km of the coordinates, nearest first. Each has its Distance in metres.
    """
    app = transport().app
    logging.info(f"Searching for bus stops within {radius_km}km of ({latitude}, {longitude})...")
    nearby = []
    for stop in get_all_bus_stops(use_cache=use_cache):
        distance = app.dist(latitude, longitude, float(stop['Latitude']), float(stop['Longitude']))
        if distance <= radius_km:
            nearby.append(app.view(stop, Distance=round(distance * 1000)))
    nearby.sort(key=lambda s: s['Distance'])
    logging.info(f"Found {len(nearby)} bus stops within {radius_km}km")
    return nearby


def get_current_location():
    """
    Attempt to get the user's current location using IP geolocation.
    This provides approximate location based on IP address.
    Returns (latitude, longitude) tuple or None if unable to determine.

    Note: This is approximate and may not work behind VPNs or corporate networks.
    For mobile apps, you'd want to use device GPS instead.
    """
    try:
        logging.info("Attempting to detect your location...")
        response = requests.get('http://ip-api.com/json/', timeout=5)
        if response.status_code == 200:
            data = response.json()
            if data.get('status') == 'success':
                lat = data.get('lat')
                lon = data.get('lon')
                city = data.get('city', 'Unknown')
                country = data.get('country', 'Unknown')
                logging.info(f"Location detected: {city}, {country} ({lat}, {lon})")
                return lat, lon
    except Exception as e:
        logging.warning(f"Could not detect location: {e}")

    return None

def get_gps_location():
    """
    Get more accurate location using geocoder library with multiple providers.
    This uses WiFi/cell tower triangulation and other methods for better accuracy.
    Returns (latitude, longitude) tuple or None if unable to determine.

    Note: Requires 'geocoder' package. Install with: pip install geocoder
    """
    try:
        # Lazy import - only load when this function is called
        import geocoder

        logging.info("Attempting to detect your location using GPS/WiFi triangulation...")

        # Try multiple providers in order of preference
        providers = [
            ('ip', 'me'),  # Uses multiple IP geolocation services
            ('google', 'me'),  # Google's geolocation API (WiFi/cell towers)
            ('osm', 'me'),  # OpenStreetMap Nominatim
        ]

        for provider, query in providers:
            try:
                logging.info(f"Trying {provider} provider...")
                g = geocoder.get(query, method=provider)

                if g.ok and g.latlng:
                    lat, lon = g.latlng
                    address = g.address or 'Unknown location'
                    logging.info(f"Location detected via {provider}: {address} ({lat}, {lon})")
                    logging.info(f"Accuracy: {g.accuracy if hasattr(g, 'accuracy') else 'Unknown'}")
                    return lat, lon
            except Exception as e:
                logging.debug(f"{provider} provider failed: {e}")
                continue

        logging.warning("All GPS providers failed")
        return None

    except ImportError:
        logging.error("geocoder library not installed. Install with: pip install geocoder")
        logging.info("Falling back to basic IP geolocation...")
        return None
    except Exception as e:
        logging.warning(f"Could not detect GPS location: {e}")
        return None


def display_bus_stop_details(bus_stop):
    """
    Display detailed information about a single bus stop.
    """
    if not bus_stop:
        print("\nBus stop not found.\n")
        return

    print("\n" + "="*80)
    print("Bus Stop Details")
    print("="*80)
    print(f"Code:        {bus_stop['BusStopCode']}")
    print(f"Description: {bus_stop['Description']}")
    print(f"Road Name:   {bus_stop['RoadName']}")
    print(f"Latitude:    {bus_stop['Latitude']}")
    print(f"Longitude:   {bus_stop['Longitude']}")
    print("="*80 + "\n")

def display_road_search_results(road_name, bus_stops):
    """
    Display search results for bus stops on a road.
    """
    if not bus_stops:
        print(f"\nNo bus stops found on '{road_name}'.\n")
        return

    print("\n" + "="*80)
    print(f"Bus Stops on '{road_name}' ({len(bus_stops)} found)")
    print("="*80)
    print(f"{'Code':<8} {'Description':<50} {'Road Name':<20}")
    print("-"*80)

    for stop in bus_stops:
        code = stop['BusStopCode']
        desc = stop['Description'][:49]
        road = stop['RoadName'][:19]

        print(f"{code:<8} {desc:<50} {road:<20}")

    print("="*80)
    print(f"\nTotal: {len(bus_stops)} bus stops found\n")


def display_bus_stops(bus_stops):
    """
    Display the list of nearby bus stops in a readable format.
    """
    if not bus_stops:
        logging.info("No bus stops found in the specified area.")
        return

    print("\n" + "="*80)
    print(f"{'Code':<8} {'Road Name':<25} {'Description':<30} {'Distance (m)':<12}")
    print("="*80)

    for stop in bus_stops:
        code = stop['BusStopCode']
        road = stop['RoadName'][:24]
        desc = stop['Description'][:29]
        dist = stop['Distance']

        print(f"{code:<8} {road:<25} {desc:<30} {dist:<12}")

    print("="*80)
    print(f"\nTotal: {len(bus_stops)} bus stops found\n")


def format_arrival_time(estimated_arrival):
    """
    Format the estimated arrival time into a human-readable string.
    Returns minutes until arrival or 'Arriving' if less than 1 minute.
    """
    if not estimated_arrival or estimated_arrival == "":
        return "N/A"

    try:
        arrival_time = datetime.fromisoformat(estimated_arrival.replace('Z', '+00:00'))
        now = datetime.now(arrival_time.tzinfo)
        diff = (arrival_time - now).total_seconds() / 60

        if diff < 1:
            return "Arriving"
        else:
            return f"{int(diff)} min"
    except Exception as e:
        logging.debug(f"Error parsing arrival time: {e}")
        return "N/A"

def get_load_indicator(load):
    """
    Convert load status to a visual indicator.
    SEA = Seats Available, SDA = Standing Available, LSD = Limited Standing
    """
    load_map = {
        'SEA': '🟢 Seats',
        'SDA': '🟡 Standing',
        'LSD': '🔴 Limited'
    }
    return load_map.get(load, load or 'N/A')


def display_bus_arrivals(bus_stop_code, arrival_data):
    """
    Display bus arrival times for a specific bus stop in a readable format.
    """
    if not arrival_data:
        logging.error(f"No arrival data available for bus stop {bus_stop_code}")
        return

    services = arrival_data.get('Services', [])

    if not services:
        print(f"\nNo buses currently serving bus stop {bus_stop_code}\n")
        return

    # Get bus stop metadata from arrival data
    bus_stop_code = arrival_data.get('BusStopCode', bus_stop_code)

    # Try to get bus stop details for description
    try:
        bus_stop_info = get_bus_stop_by_code(bus_stop_code, use_cache=True)
        if bus_stop_info:
            description = bus_stop_info.get('Description', '')
            road_name = bus_stop_info.get('RoadName', '')
            stop_header = f"Bus Stop: {bus_stop_code} - {description}"
            if road_name:
                stop_header += f" ({road_name})"
        else:
            stop_header = f"Bus Stop: {bus_stop_code}"
    except Exception as e:
        logging.debug(f"Could not fetch bus stop details: {e}")
        stop_header = f"Bus Stop: {bus_stop_code}"

    # Display bus stop info
    print("\n" + "="*90)
    print(stop_header)
    print("="*90)
    print(f"{'Bus':<8} {'Next Bus':<12} {'Load':<18} {'2nd Bus':<12} {'3rd Bus':<12}")
    print("-"*90)

    for service in services:
        bus_no = service.get('ServiceNo', 'N/A')

        # Next bus
        next_bus = service.get('NextBus') or {}
        next_arrival = format_arrival_time(next_bus.get('EstimatedArrival'))
        next_load = get_load_indicator(next_bus.get('Load'))

        # Second bus
        next_bus_2 = service.get('NextBus2') or {}
        arrival_2 = format_arrival_time(next_bus_2.get('EstimatedArrival'))

        # Third bus
        next_bus_3 = service.get('NextBus3') or {}
        arrival_3 = format_arrival_time(next_bus_3.get('EstimatedArrival'))

        print(f"{bus_no:<8} {next_arrival:<12} {next_load:<18} {arrival_2:<12} {arrival_3:<12}")

    print("="*90)
    print(f"\nTotal: {len(services)} bus services")
    print("Legend: 🟢 Seats Available | 🟡 Standing Available | 🔴 Limited Standing\n")


# ---------------------------------------------------------------- the commands: each fetches with transport_core and prints
RULE = "=" * 80


def heading(text):
    print(f"\n{RULE}\n{text}\n{RULE}")


def stop_name(stop):
    road = f" ({stop['road']})" if stop.get("road") else ""
    return f"{stop['code']} {stop['name']}{road}".strip()


def bus_details(bus):
    return ", ".join(x for x in (bus["load"], bus["type"], "wheelchair accessible" if bus["wheelchair"] else "") if x)


def show_search(found):
    if found["services"]:
        heading("Bus services")
        for s in found["services"]:
            print(f"{s['service']:<8} {s['from']} - {s['to'] if not s['loop'] else 'loop at ' + s['loop']}")
    if found["stations"]:
        heading("Stations")
        for s in found["stations"]:
            print(f"{s['name']:<30} {', '.join(s['codes'])}")
    if found["places"]:
        heading("Places")
        for p in found["places"]:
            print(f"{p['name']}: {p['address']} ({p['lat']}, {p['lon']})")
    if found["stops"]:
        heading("Bus stops")
        for s in found["stops"]:
            print(f"{s['code']:<8} {s['name']:<40} {s['road']}")
    if not any(found[k] for k in ("services", "stations", "places", "stops")):
        print("\nNothing found.")
    if found.get("note"):
        print(f"\n{found['note']}")


def show_arrivals(found):
    heading(f"{stop_name(found['stop'])}  at {found['as_of'][11:16]}")
    if not found["services"]:
        print("No buses listed.")
    for s in found["services"]:
        for n, bus in enumerate(s["buses"]):
            due = "Arriving" if bus["minutes"] < 1 else f"{bus['minutes']} min"
            timetable = " (timetable)" if bus.get("timetable_only") else ""
            print(f"{s['service'] if n == 0 else '':<8} {due + timetable:<20} {bus_details(bus)}")


def show_stop(stop):
    heading(stop_name(stop))
    print(f"Latitude {stop['lat']}, longitude {stop['lon']}")


def show_nearby(found):
    heading(f"Bus stops within {found['radius_km']} km of {found['near']['name']}")
    for s in found["stops"]:
        print(f"{s['metres']:>5} m  {s['code']:<8} {s['name']:<40} {s['road']}")
    if not found["stops"]:
        print("None.")


def show_service(s):
    for way in s["directions"]:
        heading(f"Bus {s['service']}, direction {way['direction']}: {way['from']} to {way['to']} ({len(way['stops'])} stops)")
        for n, stop in enumerate(way["stops"], 1):
            print(f"{n:>3}  {stop['code']:<8} {stop['name']:<40} {stop['road']}")


def show_buses(found):
    for way in found["directions"]:
        heading(f"Bus {found['service']} to {way['to']} (direction {way['direction']})  at {found['as_of'][11:16]}")
        for bus in way["buses"]:
            print(f"Next stop {stop_name(bus['next_stop'])}: {bus_details(bus)}")
        if way.get("note"):
            print(way["note"])


def show_first_last(found):
    heading(f"First and last buses at {stop_name(found['stop'])}")
    print(f"{'Bus':<8} {'Weekdays':<16} {'Saturdays':<16} Sundays")
    for s in found["services"]:
        times = [" - ".join(t or "none" for t in s[day]) if any(s[day]) else "none" for day in ("weekday", "saturday", "sunday")]
        print(f"{s['service']:<8} {times[0]:<16} {times[1]:<16} {times[2]}")
    if not found["services"]:
        print("No services listed.")


def show_alerts(found):
    lines = f" on {', '.join(found['lines'])}" if found["lines"] else ""
    heading(f"Train disruption{lines}" if found["train_disruption"] else "No train disruption")
    for title, notices in (("Train notices", found["train_notices"]), ("Bus notices", found["bus_notices"])):
        if notices:
            print(f"{title}:")
            for n in notices:
                print(f"- {n}")


def show_crowd(found):
    heading(f"{found['line_name']}: how busy its stations are" + (f", until {found['until'][11:16]}" if found["until"] else ""))
    for s in found["stations"]:
        print(f"{s['code']:<6} {s['name']:<30} {s['crowd']}")


def show_journeys(found):
    heading(f"{found['from']['name']} to {found['to']['name']}, leaving {found['as_of'][11:16]}")
    for n, j in enumerate(found["journeys"], 1):
        facts = [f"{j['minutes']} min", f"{j['changes']} change{'' if j['changes'] == 1 else 's'}", f"{j['walk_metres']} m on foot"]
        if j["fare"]:
            facts.append(f"fare {j['fare']}")
        if j["leave_in_minutes"]:
            facts.append(f"leave in {j['leave_in_minutes']} min")
        print(f"\n{n}. {', '.join(facts)} ({' and '.join(j['found_by'])})")
        for leg in j["legs"]:
            to = " ".join(x for x in (leg["to"].get("code"), leg["to"]["name"]) if x)
            start = " ".join(x for x in (leg["from"].get("code"), leg["from"]["name"]) if x)
            if leg["mode"] == "walk" and not leg["metres"]:
                print(f"   Change to {to} ({leg['minutes']} min)")
            elif leg["mode"] == "walk":
                print(f"   Walk {leg['metres']} m to {to} ({leg['minutes']} min)")
            else:
                ride = leg["line_name"] or leg["line"] if leg["mode"] == "train" else "Bus " + " or ".join([leg["service"], *leg.get("or_services", [])])
                print(f"   {ride}: {start} to {to} ({leg['stops']} stop{'' if leg['stops'] == 1 else 's'}, {leg['minutes']} min, wait about {leg['wait_minutes']} min)")
    if found.get("notes"):
        print()
        for note in found["notes"]:
            print(note)


def nearby_command(args):
    if args.at:
        near = transport().locate(args.at)
    else:
        lat, lon = (args.lat, args.lon) if args.lat is not None else detect_location(args.gps)
        near = {"name": f"{lat}, {lon}", "lat": lat, "lon": lon}
    return {"near": near, "radius_km": args.radius, "stops": transport().nearby(near["lat"], near["lon"], args.radius)}


# name: (what it does, how to fetch, how to print)
COMMANDS = {
    "search": ("Find bus services, stations, stops and places", lambda a: transport().search(a.query), show_search),
    "arrivals": ("Live bus arrivals at a stop", lambda a: transport().arrivals(a.stop, a.service), show_arrivals),
    "stop": ("Details of a bus stop", lambda a: transport().stop(a.stop), show_stop),
    "nearby": ("Bus stops near a place or your location", nearby_command, show_nearby),
    "bus": ("A bus service's stops, in order", lambda a: transport().service(a.service), show_service),
    "buses": ("Where a service's buses are now", lambda a: transport().live_buses(a.service, a.direction), show_buses),
    "firstlast": ("First and last buses at a stop", lambda a: transport().first_last(a.stop), show_first_last),
    "route": ("Journeys between two places", lambda a: transport().journey(a.origin, a.destination, a.planner, a.mode, a.walk, a.transfer), show_journeys),
    "crowd": ("How busy a train line's stations are", lambda a: transport().crowd(a.line), show_crowd),
    "alerts": ("Train disruptions, and train and bus notices", lambda a: transport().alerts(), show_alerts),
}


def add_commands(parser):
    # also taken after the command; SUPPRESS keeps a value given before it
    common = argparse.ArgumentParser(add_help=False)
    for option, text in (('--json', 'Print the result as JSON'), ('--no-cache', "Fetch LTA's lists again"), ('--debug', 'Show debug logging')):
        common.add_argument(option, action='store_true', default=argparse.SUPPRESS, help=text)
    commands = parser.add_subparsers(dest='command', metavar='command', title='commands')
    add = {name: commands.add_parser(name, help=text, description=text, parents=[common]) for name, (text, *_) in COMMANDS.items()}
    add['search'].add_argument('query', help='Bus number, station, stop, road, postal code or address')
    add['arrivals'].add_argument('stop', help='Bus stop code, e.g. 13011')
    add['arrivals'].add_argument('--service', help='Only this bus service')
    add['stop'].add_argument('stop', help='Bus stop code')
    add['nearby'].add_argument('--at', help='A place (as for route), in place of your own location')
    add['nearby'].add_argument('--lat', type=float)
    add['nearby'].add_argument('--lon', type=float)
    add['nearby'].add_argument('--radius', type=float, default=0.5, help='In kilometres (default: 0.5)')
    add['nearby'].add_argument('--gps', action='store_true', help='As the --gps option above')
    add['bus'].add_argument('service', help='Bus service number, e.g. 123 or 117M')
    add['buses'].add_argument('service', help='Bus service number')
    add['buses'].add_argument('--direction', type=int, choices=(1, 2), help='Only this direction (default: each)')
    add['firstlast'].add_argument('stop', help='Bus stop code')
    place = 'Station, bus stop code or name, lat,lon, or (with a OneMap login) a postal code, address or place'
    add['route'].add_argument('origin', help=place)
    add['route'].add_argument('destination', help='The same')
    add['route'].add_argument('--planner', choices=transport_core.PLANNERS, default='auto',
                              help="onemap, own (this project's), or both; auto is OneMap when it is set up (default: auto)")
    add['route'].add_argument('--mode', choices=('both', 'bus', 'rail'), default='both', help='Travel by (default: both)')
    add['route'].add_argument('--walk', type=int, default=600, help='Longest walk in metres, 100 to 1500 (default: 600)')
    add['route'].add_argument('--transfer', type=float, default=5, help='Minutes that each change counts as, 0 to 30 (default: 5)')
    add['crowd'].add_argument('line', help='NS, EW, NE, CC, DT, TE, BP, SK or PG, or its name')


def parse_arguments(argv=None):
    """
    Parse command line arguments (argv defaults to sys.argv[1:]).
    """
    parser = argparse.ArgumentParser(
        description='Singapore buses and trains: stops, live arrivals, journeys and more',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s search "Toa Payoh"        # Find services, stations and stops
  %(prog)s arrivals 13011            # Live arrivals at stop 13011
  %(prog)s route Bishan "Changi Airport"
  %(prog)s buses 123 --json          # Where the 123s are, as JSON

Without a command (the older options):
  %(prog)s                           # Use current location (IP-based)
  %(prog)s --bus-stop 13011          # Check arrivals at stop 13011
  %(prog)s --search-stop 13011       # Show details for stop 13011
  %(prog)s --search-road "Orchard"   # Find all stops on Orchard Road
  %(prog)s --lat 1.2834 --lon 103.8607  # Use specific coordinates
  %(prog)s --radius 1.0              # Search within 1km radius
  %(prog)s --no-cache                # Force fresh data from API
  %(prog)s --gps                     # Use advanced GPS detection
        """
    )

    parser.add_argument(
        '--bus-stop', '-b',
        type=str,
        help='Bus stop code to check arrivals (e.g., 13011)'
    )

    parser.add_argument(
        '--search-stop', '-s',
        type=str,
        help='Search for bus stop details by code (e.g., 13011)'
    )

    parser.add_argument(
        '--search-road', '-r',
        type=str,
        help='Search for bus stops by road name (e.g., "Orchard Road")'
    )

    parser.add_argument(
        '--lat',
        type=float,
        help='Latitude of the location'
    )

    parser.add_argument(
        '--lon',
        type=float,
        help='Longitude of the location'
    )

    parser.add_argument(
        '--radius',
        type=float,
        default=0.5,
        help='Search radius in kilometers (default: 0.5)'
    )

    parser.add_argument(
        '--no-cache',
        action='store_true',
        help='Force fetch fresh data from API instead of using cache'
    )

    parser.add_argument(
        '--gps',
        action='store_true',
        help='Use advanced GPS/WiFi triangulation for better location accuracy (requires geocoder library)'
    )

    parser.add_argument('--debug', action='store_true', help='Show debug logging')
    parser.add_argument('--json', action='store_true', help='With a command: print the result as JSON')
    add_commands(parser)

    args = parser.parse_args(argv)
    if (args.lat is None) != (args.lon is None):
        parser.error("--lat and --lon must be given together")
    if args.radius <= 0:
        parser.error("--radius must be greater than 0")
    if args.json and not args.command:
        parser.error("--json needs a command, such as: nearby --json")
    return args


def detect_location(use_gps=False):
    """The user's location from GPS/WiFi or IP geolocation, or DEFAULT_LOCATION when neither works."""
    location = None
    if use_gps:
        location = get_gps_location()
        if not location:
            logging.info("GPS detection failed, falling back to IP geolocation...")
    location = location or get_current_location()
    if not location:
        logging.warning("Could not detect your location: using Marina Bay Sands")
        location = DEFAULT_LOCATION
    return location


def run_command(args):
    """Run one of COMMANDS. Returns the exit code."""
    _, fetch, show = COMMANDS[args.command]
    try:
        found = fetch(args)
    except TransportError as e:
        logging.error(e)
        return 1
    if args.json:
        print(json.dumps(found, indent=2, ensure_ascii=False))
    else:
        show(found)
    return 0


def main(argv=None):
    """Run the command-line tool. Returns the exit code."""
    args = parse_arguments(argv)
    # to stderr, so that the output can be sent to a file or another program. The commands only log what goes wrong.
    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.WARNING if args.command else logging.INFO,
        format='%(asctime)s - %(levelname)s - %(message)s'
    )
    require_api_key()
    use_cache = not args.no_cache

    try:
        if args.command:
            if not use_cache:
                forget_cached_lists()
            return run_command(args)
        if args.search_stop:
            logging.info(f"Searching for bus stop: {args.search_stop}")
            display_bus_stop_details(get_bus_stop_by_code(args.search_stop, use_cache=use_cache))
        elif args.search_road:
            logging.info(f"Searching for bus stops on: {args.search_road}")
            display_road_search_results(args.search_road, search_bus_stops_by_road(args.search_road, use_cache=use_cache))
        elif args.bus_stop:
            logging.info(f"Fetching bus arrivals for bus stop: {args.bus_stop}")
            arrival_data = get_bus_arrival(args.bus_stop)
            display_bus_arrivals(args.bus_stop, arrival_data)
            if arrival_data is None:
                return 1
        else:
            if args.lat is not None:
                location = (args.lat, args.lon)
                logging.info(f"Using provided coordinates: {location}")
            else:
                location = detect_location(args.gps)
            display_bus_stops(find_nearby_bus_stops(*location, args.radius, use_cache=use_cache))
    except KeyboardInterrupt:
        return 130
    except Exception as e:
        logging.error(f"Error: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
