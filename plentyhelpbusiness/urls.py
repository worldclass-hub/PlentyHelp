"""
URL configuration for plentyhelpbusiness project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from django.conf import settings
import plentyhelpbusiness
from django.conf.urls.static import static
from django.shortcuts import redirect

urlpatterns = [
    path('admin/', admin.site.urls),

        # Apps
    path('', include('plentyhelp.urls')),
    path('teacher/', include('teacher_dashboard.urls')),
    path('student/', include('student_portal.urls')),  # Add this
    path('school/', include('school_work.urls')),  # Add this
    path('social/', include('social_media_file_extracter.urls')),  # Add this
    path('profit/', include('profit_betting.urls')),  # Add this
    path('toolkit/', include('small_business_toolkit.urls', namespace='small_business_toolkit')),



]




if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)