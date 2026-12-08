from django.urls import path

from . import views

urlpatterns = [
    path("api/route/", views.RoutePlanView.as_view(), name="route-plan"),
    path("api/health/", views.HealthView.as_view(), name="health"),
    path("", views.map_page, name="map"),
]
