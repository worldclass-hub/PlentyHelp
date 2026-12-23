from django.urls import path
from . import views

app_name = "social_media_file_extracter"

urlpatterns = [
    path("", views.social_media_home, name="social_media_home"),
    path("health/", views.health, name="health"),

    path("facebook/", views.facebook_extractor, name="extractor_home"),
    path("facebook/fetch-media-info/", views.fetch_media_info, name="fetch_media_info"),
    path("facebook/get-download-url/", views.get_download_url, name="get_download_url"),
    path("facebook/merge-urls/", views.merge_urls, name="merge_urls"),
    path("facebook/download/", views.download_facebook_media, name="download_facebook_media"),
    path("facebook/download/progress/<str:job_id>/", views.facebook_download_progress, name="facebook_download_progress"),
    path("facebook/download/file/<str:job_id>/", views.facebook_download_file, name="facebook_download_file"),

    path("instagram/", views.instagram_extractor, name="instagram_extractor"),
    path("tiktok/", views.tiktok_extractor, name="tiktok_extractor"),
    path("twitter/", views.twitter_extractor, name="twitter_extractor"),
    path("pinterest/", views.pinterest_extractor, name="pinterest_extractor"),
    path("linkedin/", views.linkedin_extractor, name="linkedin_extractor"),
    path("reddit/", views.reddit_extractor, name="reddit_extractor"),
    path("threads/", views.threads_extractor, name="threads_extractor"),
    path("snapchat/", views.snapchat_extractor, name="snapchat_extractor"),
]