from django.urls import path

from . import views

app_name = "live"

urlpatterns = [
    path("", views.lobby, name="lobby"),
    path("api/lobby/", views.api_lobby, name="api_lobby"),
    path("api/<slug:slug>/state/", views.api_state, name="api_state"),
    path("api/<slug:slug>/bet/", views.api_bet, name="api_bet"),
    path("api/<slug:slug>/round/<int:seq>/", views.round_detail, name="round"),
    path("wallet/<slug:code>/", views.wallet_callback, name="wallet"),
    path("<slug:slug>/", views.table, name="table"),
]
