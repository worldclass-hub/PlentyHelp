from django.urls import path
from . import views

app_name = 'social_media_file_extracter'

urlpatterns = [
    path('', views.extractor_home, name='extractor_home'),
    path('thumbnail/', views.proxy_thumbnail, name='proxy_thumbnail'),
    path('api/fetch/', views.fetch_media_info, name='fetch_media_info'),
    path('api/download/', views.download_media, name='download_media'),
]