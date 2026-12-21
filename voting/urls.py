from django.urls import path
from . import views

app_name = 'voting'

urlpatterns = [
    path('', views.landing_view, name='landing'),
    path('login/', views.voter_login_view, name='login'),
    path('register/', views.voter_register_view, name='register'),
    path('vote/', views.ballot_view, name='ballot'),
    path('success/', views.vote_success_view, name='success'),
    path('logout/', views.voter_logout_view, name='logout'),
    path('results/', views.public_results_view, name='public_results'),
]
