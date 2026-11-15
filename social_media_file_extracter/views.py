import os
import re
import sys
import uuid
import shutil
import logging
import tempfile
import subprocess
import mimetypes

from urllib.parse import urlparse, quote
from pathlib import Path

from django.shortcuts import render, redirect
from django.http import JsonResponse, FileResponse, HttpResponse, StreamingHttpResponse
from django.views.decorators.http import require_POST, require_GET
from django.contrib import messages
from django.utils import timezone
from django.conf import settings

from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

from .models import ExtractionLog


logger = logging.getLogger(__name__)

# ============================================================
# CONFIG
# ============================================================
RATE_LIMIT_PER_DAY = 30
MAX_DURATION_SECONDS = 60 * 60 * 2   # 2 hours
# Temp folder for downloads (auto-cleaned)
DOWNLOAD_TMP_DIR = os.path.join(tempfile.gettempdir(), 'plentyhelp_extractor')
os.makedirs(DOWNLOAD_TMP_DIR, exist_ok=True)

SUPPORTED_DOMAINS = [
    'youtube.com', 'youtu.be', 'm.youtube.com',
    'tiktok.com', 'vm.tiktok.com',
    'instagram.com', 'www.instagram.com',
    'facebook.com', 'www.facebook.com', 'fb.watch',
    'twitter.com', 'x.com', 'mobile.twitter.com',
    'vimeo.com', 'dailymotion.com', 'twitch.tv',
    'reddit.com', 'www.reddit.com', 'soundcloud.com',
]


# ============================================================
# HELPERS
# ============================================================
def get_session_id(request):
    if 'extractor_session_id' not in request.session:
        request.session['extractor_session_id'] = str(uuid.uuid4())
    return request.session['extractor_session_id']


def is_valid_media_url(url):
    if not url or not isinstance(url, str):
        return False, 'Invalid URL'
    url = url.strip()
    if not url.startswith(('http://', 'https://')):
        return False, 'URL must start with http:// or https://'
    try:
        parsed = urlparse(url)
        hostname = (parsed.hostname or '').lower()
        allowed = any(hostname == d or hostname.endswith('.' + d) for d in SUPPORTED_DOMAINS)
        if not allowed:
            return False, 'Unsupported platform. Try YouTube, TikTok, Instagram, Facebook, X, Vimeo, etc.'
        return True, None
    except Exception:
        return False, 'Malformed URL'


def detect_platform(url):
    u = url.lower()
    if 'youtu' in u: return 'YouTube'
    if 'tiktok' in u: return 'TikTok'
    if 'instagram' in u: return 'Instagram'
    if 'facebook' in u or 'fb.watch' in u: return 'Facebook'
    if 'twitter' in u or 'x.com' in u: return 'X (Twitter)'
    if 'vimeo' in u: return 'Vimeo'
    if 'dailymotion' in u: return 'Dailymotion'
    if 'twitch' in u: return 'Twitch'
    if 'reddit' in u: return 'Reddit'
    if 'soundcloud' in u: return 'SoundCloud'
    return 'Unknown'


def _find_node_path():
    """Find Node.js executable for yt-dlp JS runtime"""
    for candidate in ['/opt/homebrew/bin/node', '/usr/local/bin/node', '/usr/bin/node']:
        if os.path.exists(candidate):
            return candidate
    node = shutil.which('node')
    return node


def _find_ffmpeg_path():
    """Find ffmpeg executable"""
    for candidate in ['/opt/homebrew/bin/ffmpeg', '/usr/local/bin/ffmpeg', '/usr/bin/ffmpeg']:
        if os.path.exists(candidate):
            return candidate
    ffmpeg = shutil.which('ffmpeg')
    return ffmpeg


def _base_ydl_opts():
    opts = {
        'quiet': True,
        'no_warnings': True,
        'noplaylist': True,
        'nocheckcertificate': True,
        'socket_timeout': 30,
        'retries': 3,
        'geo_bypass': True,
        'http_headers': {
            'User-Agent': (
                'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
                'AppleWebKit/537.36 (KHTML, like Gecko) '
                'Chrome/125.0.0.0 Safari/537.36'
            ),
        },
    }
    # Critical: tell yt-dlp where Node & ffmpeg are
    node_path = _find_node_path()
    if node_path:
        opts['js_runtimes'] = {'node': {'path': node_path}}
    ffmpeg_path = _find_ffmpeg_path()
    if ffmpeg_path:
        opts['ffmpeg_location'] = ffmpeg_path
    return opts


def _human_size(num_bytes):
    if not num_bytes:
        return '~'
    for unit in ['B', 'KB', 'MB', 'GB']:
        if num_bytes < 1024:
            return f'{num_bytes:.1f} {unit}'
        num_bytes /= 1024
    return f'{num_bytes:.1f} TB'


def _human_duration(seconds):
    if not seconds:
        return '0:00'
    seconds = int(seconds)
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h:
        return f'{h}:{m:02d}:{s:02d}'
    return f'{m}:{s:02d}'


def _cleanup_old_files(max_age_seconds=600):
    """Delete temp files older than 10 minutes (safety net)"""
    try:
        now = timezone.now().timestamp()
        for f in Path(DOWNLOAD_TMP_DIR).glob('*'):
            try:
                if now - f.stat().st_mtime > max_age_seconds:
                    f.unlink()
            except Exception:
                pass
    except Exception:
        pass


# ============================================================
# HOME
# ============================================================
def extractor_home(request):
    session_id = get_session_id(request)
    today_count = ExtractionLog.get_today_count(session_id)
    remaining = max(0, RATE_LIMIT_PER_DAY - today_count)

    context = {
        'remaining_downloads': remaining,
        'rate_limit': RATE_LIMIT_PER_DAY,
        'supported_platforms': [
            {'name': 'YouTube', 'icon': 'fa-youtube', 'color': '#FF0000'},
            {'name': 'TikTok', 'icon': 'fa-tiktok', 'color': '#000000'},
            {'name': 'Instagram', 'icon': 'fa-instagram', 'color': '#E4405F'},
            {'name': 'Facebook', 'icon': 'fa-facebook', 'color': '#1877F2'},
            {'name': 'X (Twitter)', 'icon': 'fa-twitter', 'color': '#1DA1F2'},
            {'name': 'Vimeo', 'icon': 'fa-vimeo', 'color': '#1AB7EA'},
        ],
    }
    return render(request, 'social_media_file_extracter/extractor_home.html', context)


# ============================================================
# THUMBNAIL PROXY (so thumbnails load reliably)
# ============================================================
@require_GET
def proxy_thumbnail(request):
    """Proxy the thumbnail image so it loads even if the source blocks referrers"""
    import urllib.request
    thumb_url = request.GET.get('url', '')
    if not thumb_url or not thumb_url.startswith(('http://', 'https://')):
        return HttpResponse('Invalid URL', status=400)

    # Only allow known image hosts
    allowed_hosts = ('ytimg.com', 'ggpht.com', 'tiktokcdn.com', 'cdninstagram.com', 'fbcdn.net', 'twimg.com', 'vimeocdn.com')
    try:
        host = urlparse(thumb_url).hostname or ''
        if not any(host.endswith(h) for h in allowed_hosts):
            return HttpResponse('Host not allowed', status=403)
    except Exception:
        return HttpResponse('Invalid URL', status=400)

    try:
        req = urllib.request.Request(
            thumb_url,
            headers={
                'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36',
                'Referer': 'https://www.google.com/',
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            content_type = resp.headers.get('Content-Type', 'image/jpeg')
            data = resp.read(5 * 1024 * 1024)  # max 5MB
            response = HttpResponse(data, content_type=content_type)
            response['Cache-Control'] = 'public, max-age=3600'
            return response
    except Exception as e:
        logger.warning(f'Thumbnail proxy failed: {e}')
        return HttpResponse('Thumbnail failed', status=502)


# ============================================================
# FETCH MEDIA INFO
# ============================================================
@require_POST
def fetch_media_info(request):
    session_id = get_session_id(request)
    url = (request.POST.get('url') or '').strip()

    today_count = ExtractionLog.get_today_count(session_id)
    if today_count >= RATE_LIMIT_PER_DAY:
        return JsonResponse({
            'success': False,
            'error': f'Daily limit reached ({RATE_LIMIT_PER_DAY}/day). Try tomorrow.'
        }, status=429)

    valid, err = is_valid_media_url(url)
    if not valid:
        return JsonResponse({'success': False, 'error': err}, status=400)

    platform = detect_platform(url)
    log = ExtractionLog.objects.create(
        session_id=session_id,
        url=url,
        platform=platform,
        status='PENDING'
    )

    try:
        opts = _base_ydl_opts()
        opts['skip_download'] = True
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)

        duration = info.get('duration') or 0
        if duration and duration > MAX_DURATION_SECONDS:
            log.status = 'FAILED'
            log.error_message = f'Too long ({duration}s)'
            log.save()
            return JsonResponse({
                'success': False,
                'error': f'Video too long ({duration // 60} min). Max: {MAX_DURATION_SECONDS // 60} min.'
            }, status=400)

        formats = info.get('formats') or []

        # Video formats
        video_formats = []
        seen_heights = set()
        for f in formats:
            if f.get('vcodec') in (None, 'none'):
                continue
            height = f.get('height')
            if not height:
                continue
            ext = f.get('ext') or ''
            if ext not in ('mp4', 'webm', 'mkv'):
                continue
            if height in seen_heights:
                continue
            seen_heights.add(height)
            filesize = f.get('filesize') or f.get('filesize_approx') or 0
            video_formats.append({
                'format_id': f.get('format_id'),
                'quality': f'{height}p',
                'height': height,
                'ext': 'mp4',
                'filesize': filesize,
                'filesize_display': _human_size(filesize),
            })
        video_formats.sort(key=lambda x: x['height'], reverse=True)
        video_formats = video_formats[:5]

        # Audio formats
        audio_formats = []
        seen_bitrates = set()
        for f in formats:
            if f.get('acodec') in (None, 'none'):
                continue
            if f.get('vcodec') not in (None, 'none'):
                continue
            abr = f.get('abr') or 0
            if abr < 64:
                continue
            bucket = round(abr / 32) * 32
            if bucket in seen_bitrates:
                continue
            seen_bitrates.add(bucket)
            filesize = f.get('filesize') or f.get('filesize_approx') or 0
            audio_formats.append({
                'format_id': f.get('format_id'),
                'quality': f'{int(bucket)}kbps',
                'bitrate': bucket,
                'ext': 'mp3',
                'filesize': filesize,
                'filesize_display': _human_size(filesize),
            })
        audio_formats.sort(key=lambda x: x['bitrate'], reverse=True)
        audio_formats = audio_formats[:3]

        if not audio_formats:
            audio_formats = [{
                'format_id': 'bestaudio',
                'quality': '192kbps',
                'bitrate': 192,
                'ext': 'mp3',
                'filesize': 0,
                'filesize_display': '~',
            }]

        log.title = (info.get('title') or '')[:300]
        log.status = 'SUCCESS'
        log.save()

        # ✅ Proxy the thumbnail through our server
        raw_thumb = info.get('thumbnail') or ''
        proxied_thumb = ''
        if raw_thumb:
            proxied_thumb = f"/social/thumbnail/?url={quote(raw_thumb, safe='')}"

        return JsonResponse({
            'success': True,
            'data': {
                'title': info.get('title') or 'Untitled',
                'uploader': info.get('uploader') or '',
                'thumbnail': proxied_thumb,
                'duration': duration,
                'duration_display': _human_duration(duration),
                'platform': platform,
                'url': url,
                'video_formats': video_formats,
                'audio_formats': audio_formats,
            }
        })

    except DownloadError as e:
        log.status = 'FAILED'
        log.error_message = str(e)[:500]
        log.save()
        logger.warning(f'yt-dlp DownloadError: {e}')
        return JsonResponse({
            'success': False,
            'error': 'Could not extract media. Link may be private, deleted, or unsupported.'
        }, status=400)

    except Exception as e:
        log.status = 'FAILED'
        log.error_message = str(e)[:500]
        log.save()
        logger.exception('Unexpected error in fetch_media_info')
        return JsonResponse({
            'success': False,
            'error': 'Something went wrong. Please try again.'
        }, status=500)


# ============================================================
# DOWNLOAD (server-side to temp file, then serve)
# ============================================================
@require_GET
def download_media(request):
    """
    Download media to a temp file on the server,
    then stream it to the browser.
    """
    session_id = get_session_id(request)
    url = (request.GET.get('url') or '').strip()
    format_id = (request.GET.get('format_id') or '').strip()
    mode = (request.GET.get('mode') or 'video').strip()
    quality_label = (request.GET.get('quality') or '').strip()

    logger.info(f'📥 Download request: mode={mode}, format_id={format_id}, url={url}')

    # Rate limit
    today_count = ExtractionLog.get_today_count(session_id)
    if today_count >= RATE_LIMIT_PER_DAY:
        return HttpResponse('Daily limit reached. Try again tomorrow.', status=429)

    # Validate
    valid, err = is_valid_media_url(url)
    if not valid:
        return HttpResponse(err, status=400)

    if not format_id:
        return HttpResponse('Missing format_id', status=400)

    # Cleanup any stale temp files first
    _cleanup_old_files()

    # Unique job ID
    job_id = str(uuid.uuid4())
    tmp_subdir = os.path.join(DOWNLOAD_TMP_DIR, job_id)
    os.makedirs(tmp_subdir, exist_ok=True)

    out_template = os.path.join(tmp_subdir, 'media.%(ext)s')

    try:
        opts = _base_ydl_opts()
        opts.update({
            'outtmpl': out_template,
            'noprogress': True,
            'progress_hooks': [],
        })

        if mode == 'audio':
            opts.update({
                'format': f'{format_id}/bestaudio/best',
                'postprocessors': [{
                    'key': 'FFmpegExtractAudio',
                    'preferredcodec': 'mp3',
                    'preferredquality': '192',
                }],
            })
            target_ext = 'mp3'
        else:
            opts.update({
                'format': f'{format_id}+bestaudio/{format_id}/best',
                'merge_output_format': 'mp4',
            })
            target_ext = 'mp4'

        # Run yt-dlp
        with YoutubeDL(opts) as ydl:
            ydl.download([url])

        # Find the output file
        downloaded_files = list(Path(tmp_subdir).glob('*'))
        if not downloaded_files:
            raise FileNotFoundError('Download produced no file')

        # Prefer file with target extension
        target_file = None
        for f in downloaded_files:
            if f.suffix.lower() == f'.{target_ext}':
                target_file = f
                break
        if not target_file:
            target_file = downloaded_files[0]

        file_size = target_file.stat().st_size
        if file_size == 0:
            raise FileNotFoundError('Downloaded file is empty')

        logger.info(f'✅ Download complete: {target_file} ({_human_size(file_size)})')

        # Build a nice filename
        safe_title = re.sub(r'[^A-Za-z0-9_-]+', '_', (request.GET.get('title') or 'plentyhelp_media'))[:80]
        if not safe_title:
            safe_title = 'plentyhelp_media'
        final_filename = f'{safe_title}.{target_ext}'

        # Detect content type
        content_type = mimetypes.guess_type(str(target_file))[0] or 'application/octet-stream'

        # Open file and delete temp dir after response closes
        file_handle = open(target_file, 'rb')
        response = FileResponse(
            file_handle,
            as_attachment=True,
            filename=final_filename,
            content_type=content_type,
        )

        # Delete temp folder after response is done streaming
        original_close = response.close
        def cleanup_on_close():
            try:
                original_close()
            finally:
                try:
                    shutil.rmtree(tmp_subdir, ignore_errors=True)
                except Exception:
                    pass
        response.close = cleanup_on_close

        return response

    except Exception as e:
        logger.exception(f'Download error: {e}')
        # Cleanup temp dir on error
        try:
            shutil.rmtree(tmp_subdir, ignore_errors=True)
        except Exception:
            pass
        return HttpResponse(f'Download failed: {str(e)[:200]}', status=500)