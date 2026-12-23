from django.urls import path

from books import views

urlpatterns = [
    path("health/", views.health),
    path("evidence/<int:pk>/", views.evidence),
    path("", views.home),
    path("api/", views.api),
]
