import logging

from django.shortcuts import render
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import FuelStation
from .serializers import RouteRequestSerializer
from .services.geocoding import GeocodingError
from .services.optimizer import NoFeasiblePlan
from .services.osrm import RoutingError
from .services.planner import plan_trip

logger = logging.getLogger(__name__)


class RoutePlanView(APIView):
    """
    Plan a US truck route with the cheapest fuel stops.

    GET  /api/route/?start=Chicago, IL&finish=Houston, TX
    POST /api/route/  {"start": "Chicago, IL", "finish": "Houston, TX"}
    """

    def get(self, request):
        return self._plan(request.query_params)

    def post(self, request):
        return self._plan(request.data)

    def _plan(self, data):
        serializer = RouteRequestSerializer(data=data)
        serializer.is_valid(raise_exception=True)
        v = serializer.validated_data
        try:
            result = plan_trip(v["start"], v["finish"], v["start_fuel_percent"], v["include_geometry"],
                               v["stop_penalty"])
        except GeocodingError as exc:
            return Response({"error": "location_not_found", "detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        except NoFeasiblePlan as exc:
            return Response({"error": "no_feasible_fuel_plan", "detail": str(exc)},
                            status=status.HTTP_422_UNPROCESSABLE_ENTITY)
        except RoutingError as exc:
            logger.warning("Routing failed: %s", exc)
            return Response({"error": "routing_failed", "detail": str(exc)}, status=status.HTTP_502_BAD_GATEWAY)
        return Response(result)


class HealthView(APIView):
    def get(self, request):
        return Response({"status": "ok", "fuel_stations": FuelStation.objects.count()})


def map_page(request):
    """Interactive map that calls the JSON API (handy for demos)."""
    return render(request, "routing/map.html", {
        "start": request.GET.get("start", "New York, NY"),
        "finish": request.GET.get("finish", "Los Angeles, CA"),
    })
