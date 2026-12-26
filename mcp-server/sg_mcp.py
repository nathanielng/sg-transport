"""
The MCP server's tools. The local server and the hosted one both serve these, and AgentCore Gateway is given the same list.

Each tool calls transport_core.py, which the command line uses too, so all of them answer as the web app does.
"""
import functools
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from transport_core import TransportError

INSTRUCTIONS = """Singapore public transport: live bus arrivals, bus services and where their buses are, first and last
buses, MRT and LRT crowds and alerts, and journey planning. Data is from LTA DataMall and OneMap. Times are Singapore time.
Bus stops have five-digit codes: use search or nearby_stops to find one. plan_journey takes places as people write them."""

StopCode = Annotated[str, Field(description="Five-digit bus stop code, such as 83139", pattern=r"^\d{5}$")]
BusNumber = Annotated[str, Field(description="Bus service number, such as 123 or 117M", min_length=1, max_length=10)]
PLACE = ("a station (Bishan), bus stop code or name, latitude,longitude (1.3508,103.8481), or, if the server has a OneMap login, "
         "a postal code, address or place name")


def make_server(get_transport):
    """get_transport() gives the transport_core.Transport to use. It is called when a tool is, not before, so that
    connecting and listing the tools need neither a key nor LTA."""
    server = MCPServer("sg-transport", title="Singapore Bus & Train", instructions=INSTRUCTIONS, version="1.0.0",
                       website_url="https://github.com/nathanielng/sg-transport", log_level=None, subscriptions=False)

    def tool(title):
        def register(fn):
            @functools.wraps(fn)
            def call(**arguments):
                try:
                    return fn(get_transport(), **arguments)
                except TransportError as e:
                    raise ToolError(str(e)) from None

            # the first parameter is ours, not the caller's
            call.__signature__ = _without_first(fn)
            call.__annotations__ = {k: v for k, v in fn.__annotations__.items() if k != "transport"}
            del call.__wrapped__
            server.add_tool(call, title=title, annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True))
            return fn
        return register

    @tool("Search buses, stations, stops and places")
    def search(transport, query: Annotated[str, Field(description="Bus number, station, stop name or code, road, postal code or address", min_length=1, max_length=80)]) -> dict[str, Any]:
        """Find bus services by number, MRT and LRT stations, bus stops by name, road or code, and places."""
        return transport.search(query)

    @tool("Live bus arrivals")
    def bus_arrivals(transport, stop_code: StopCode,
                     service_no: Annotated[str | None, Field(description="Only this bus service")] = None) -> dict[str, Any]:
        """The next three buses of each service at a bus stop: minutes until they come, how full they are and what kind they are."""
        return transport.arrivals(stop_code, service_no)

    @tool("Bus stops nearby")
    def nearby_stops(transport, place: Annotated[str, Field(description=f"Where: {PLACE}")],
                     radius_km: Annotated[float, Field(description="0.1 to 2 km", ge=0.1, le=2)] = 0.5) -> dict[str, Any]:
        """Bus stops near a place, nearest first (at most 20)."""
        near = transport.locate(place)
        return {"near": near, "stops": transport.nearby(near["lat"], near["lon"], radius_km, limit=20)}

    @tool("A bus service's route")
    def bus_service(transport, service_no: BusNumber) -> dict[str, Any]:
        """A bus service's stops, in order, for each direction."""
        return transport.service(service_no)

    @tool("Where a service's buses are")
    def live_buses(transport, service_no: BusNumber,
                   direction: Annotated[Literal[1, 2] | None, Field(description="1 or 2, as bus_service numbers them. Leave out for each direction")] = None) -> dict[str, Any]:
        """Where the buses of a service are now, with the next stop of each. For when a bus reaches a stop, use bus_arrivals."""
        return transport.live_buses(service_no, direction)

    @tool("First and last buses")
    def first_last_bus(transport, stop_code: StopCode) -> dict[str, Any]:
        """First and last bus times of each service at a stop, as [first, last], on weekdays, Saturdays and Sundays."""
        return transport.first_last(stop_code)

    @tool("Service alerts")
    def service_alerts(transport) -> dict[str, Any]:
        """Train disruptions now, and LTA's train and bus notices."""
        return transport.alerts()

    @tool("Station crowds")
    def station_crowd(transport, line: Annotated[str, Field(description="NS, EW, NE, CC, DT, TE, BP, SK or PG, or the line's name")]) -> dict[str, Any]:
        """How busy each station of an MRT or LRT line is now: low, moderate or high."""
        return transport.crowd(line)

    @tool("Plan a journey")
    def plan_journey(transport,
                     origin: Annotated[str, Field(description=f"Where from: {PLACE}", min_length=1, max_length=80)],
                     destination: Annotated[str, Field(description="Where to, written the same ways", min_length=1, max_length=80)],
                     mode: Annotated[Literal["both", "bus", "rail"], Field(description="Travel by bus, rail, or both")] = "both",
                     planner: Annotated[Literal["auto", "onemap", "own", "both"], Field(description=(
                         "onemap has timetables and fares; own is this project's planner, with estimated times; both asks the two; "
                         "auto is onemap if the server has a login for it, or own"))] = "auto",
                     max_walk_metres: Annotated[int, Field(description="Longest walk, 100 to 1500", ge=100, le=1500)] = 600,
                     change_cost_minutes: Annotated[float, Field(description="Minutes that each change counts as when ranking, 0 to 30", ge=0, le=30)] = 5) -> dict[str, Any]:
        """Journeys between two places by bus, MRT and LRT, leaving now. "from" and "to" in the answer say which places
        were understood; check "others" there if a name could mean several."""
        return transport.journey(origin, destination, planner, mode, max_walk_metres, change_cost_minutes)

    return server


def _without_first(fn):
    import inspect

    signature = inspect.signature(fn)
    return signature.replace(parameters=list(signature.parameters.values())[1:])
