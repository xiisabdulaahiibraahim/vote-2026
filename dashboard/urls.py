from django.urls import path
from . import views

app_name = 'dashboard'

urlpatterns = [
    path('login/', views.admin_login_view, name='login'),
    path('logout/', views.admin_logout_view, name='logout'),
    path('2fa/', views.admin_totp_setup_view, name='totp'),
    path('', views.dashboard_index_view, name='index'),
]
