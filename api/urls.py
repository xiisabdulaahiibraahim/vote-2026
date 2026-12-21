from django.urls import path
from . import views

app_name = 'api'

urlpatterns = [
    # Voter & Public endpoints (support with/without trailing slash via explicit paths)
    path('voter/login', views.VoterLoginAPIView.as_view(), name='voter_login'),
    path('voter/login/', views.VoterLoginAPIView.as_view()),
    path('voter/register', views.VoterRegisterAPIView.as_view(), name='voter_register'),
    path('voter/register/', views.VoterRegisterAPIView.as_view()),
    path('voter/logout', views.VoterLogoutAPIView.as_view(), name='voter_logout'),
    path('voter/logout/', views.VoterLogoutAPIView.as_view()),
    path('candidates', views.CandidateListAPIView.as_view(), name='candidates'),
    path('candidates/', views.CandidateListAPIView.as_view()),
    path('election/status', views.ElectionStatusAPIView.as_view(), name='election_status'),
    path('election/status/', views.ElectionStatusAPIView.as_view()),
    path('vote', views.CastVoteAPIView.as_view(), name='cast_vote'),
    path('vote/', views.CastVoteAPIView.as_view()),

    # Admin Live Results & Stats
    path('admin/results', views.AdminResultsAPIView.as_view(), name='admin_results'),
    path('admin/results/', views.AdminResultsAPIView.as_view()),
    path('admin/stats', views.AdminStatsAPIView.as_view(), name='admin_stats'),
    path('admin/stats/', views.AdminStatsAPIView.as_view()),

    # Admin Candidates CRUD
    path('admin/candidates', views.AdminCandidateListCreateAPIView.as_view(), name='admin_candidates'),
    path('admin/candidates/', views.AdminCandidateListCreateAPIView.as_view()),
    path('admin/candidates/<int:pk>', views.AdminCandidateDetailAPIView.as_view(), name='admin_candidate_detail'),
    path('admin/candidates/<int:pk>/', views.AdminCandidateDetailAPIView.as_view()),

    # Admin Voters CRUD & Actions
    path('admin/voters', views.AdminVoterListCreateAPIView.as_view(), name='admin_voters'),
    path('admin/voters/', views.AdminVoterListCreateAPIView.as_view()),
    path('admin/voters/import', views.AdminVoterImportAPIView.as_view(), name='admin_voters_import'),
    path('admin/voters/import/', views.AdminVoterImportAPIView.as_view()),
    path('admin/voters/<int:pk>', views.AdminVoterDetailAPIView.as_view(), name='admin_voter_detail'),
    path('admin/voters/<int:pk>/', views.AdminVoterDetailAPIView.as_view()),
    path('admin/voters/<int:pk>/reset-pin', views.AdminVoterResetPinAPIView.as_view(), name='admin_voter_reset_pin'),
    path('admin/voters/<int:pk>/reset-pin/', views.AdminVoterResetPinAPIView.as_view()),
    path('admin/voters/<int:pk>/toggle-block', views.AdminVoterToggleBlockAPIView.as_view(), name='admin_voter_toggle_block'),
    path('admin/voters/<int:pk>/toggle-block/', views.AdminVoterToggleBlockAPIView.as_view()),

    # Admin Locations CRUD
    path('admin/locations', views.AdminLocationListCreateAPIView.as_view(), name='admin_locations'),
    path('admin/locations/', views.AdminLocationListCreateAPIView.as_view()),
    path('admin/locations/<int:pk>', views.AdminLocationDetailAPIView.as_view(), name='admin_location_detail'),
    path('admin/locations/<int:pk>/', views.AdminLocationDetailAPIView.as_view()),

    # Admin Election Control
    path('admin/election/<str:action_name>', views.AdminElectionControlAPIView.as_view(), name='admin_election_control'),
    path('admin/election/<str:action_name>/', views.AdminElectionControlAPIView.as_view()),

    # Admin Exports, Audit Log, Notifications & Backups
    path('admin/export/<str:fmt>', views.AdminExportAPIView.as_view(), name='admin_export'),
    path('admin/export/<str:fmt>/', views.AdminExportAPIView.as_view()),
    path('admin/audit-logs', views.AdminAuditLogAPIView.as_view(), name='admin_audit_logs'),
    path('admin/audit-logs/', views.AdminAuditLogAPIView.as_view()),
    path('admin/notifications', views.AdminNotificationsAPIView.as_view(), name='admin_notifications'),
    path('admin/notifications/', views.AdminNotificationsAPIView.as_view()),
    path('admin/notifications/read', views.AdminNotificationsAPIView.as_view(), name='admin_notifications_read'),
    path('admin/notifications/read/', views.AdminNotificationsAPIView.as_view()),
    path('admin/backups', views.AdminBackupsAPIView.as_view(), name='admin_backups'),
    path('admin/backups/', views.AdminBackupsAPIView.as_view()),
]
