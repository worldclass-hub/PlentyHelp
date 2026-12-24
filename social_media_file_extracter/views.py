import html
import http.cookiejar
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from urllib.parse import urlparse

import yt_dlp

from django.http import FileResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST


logger = logging.getLogger(__name__)


# ==========================================
# SECURITY HEADERS
# ==========================================

def _apply_security_headers(response):
    response["X-Frame-Options"] = "SAMEORIGIN"
    response["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response["X-Content-Type-Options"] = "nosniff"
    response["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    return response


# ==========================================
# HEALTH CHECK (for UptimeRobot / Cloudflare)
# ==========================================

@require_GET
def health(request):
    return JsonResponse({
        "ok": True,
        "time": time.time(),
        "active_downloads": sum(
            1 for j in DOWNLOAD_JOBS.values()
            if j.get("status") in ("queued", "downloading", "processing")
        ),
        "active_merges": sum(ACTIVE_MERGES.values()),
        "metadata_cache_size": len(MEDIA_INFO_CACHE),
        "url_cache_size": len(URL_CACHE),
    })


# ==========================================
# SOCIAL MEDIA HOME PAGE
# ==========================================

def social_media_home(request):
    response = render(
        request,
        "social_media_file_extracter/social_media_home.html"
    )
    return _apply_security_headers(response)


# ==========================================
# PLATFORM PAGES
# ==========================================

def facebook_extractor(request):
    response = render(request, "social_media_file_extracter/facebook.html")
    return _apply_security_headers(response)


def instagram_extractor(request):
    response = render(request, "social_media_file_extracter/instagram.html")
    return _apply_security_headers(response)


def tiktok_extractor(request):
    response = render(request, "social_media_file_extracter/tiktok.html")
    return _apply_security_headers(response)


def twitter_extractor(request):
    response = render(request, "social_media_file_extracter/twitter.html")
    return _apply_security_headers(response)


def pinterest_extractor(request):
    response = render(request, "social_media_file_extracter/pinterest.html")
    return _apply_security_headers(response)


def linkedin_extractor(request):
    response = render(request, "social_media_file_extracter/linkedin.html")
    return _apply_security_headers(response)


def reddit_extractor(request):
    response = render(request, "social_media_file_extracter/reddit.html")
    return _apply_security_headers(response)


def threads_extractor(request):
    response = render(request, "social_media_file_extracter/threads.html")
    return _apply_security_headers(response)


def snapchat_extractor(request):
    response = render(request, "social_media_file_extracter/snapchat.html")
    return _apply_security_headers(response)


# ==========================================
# FACEBOOK URL VALIDATION
# ==========================================

FACEBOOK_DOMAINS = {
    "facebook.com",
    "www.facebook.com",
    "m.facebook.com",
    "web.facebook.com",
    "fb.watch",
    "fb.com",
}


def is_valid_facebook_url(value):
    try:
        parsed_url = urlparse(value)
        if parsed_url.scheme not in ("http", "https"):
            return False
        if parsed_url.username or parsed_url.password:
            return False
        hostname = (parsed_url.hostname or "").lower().rstrip(".")
        allowed_host = (
            hostname in FACEBOOK_DOMAINS
            or hostname.endswith(".facebook.com")
        )
        if not allowed_host:
            return False
        if parsed_url.port not in (None, 80, 443):
            return False
        return True
    except (TypeError, ValueError):
        return False


# ==========================================
# FACEBOOK MOBILE SHARE LINK RESOLUTION
# ==========================================

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _clean_facebook_canonical_url(url):
    parsed = urllib.parse.urlparse(url)
    query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
    for tracking in ("mibextid", "rdid", "share_url", "ref", "refid", "sfnsn",
                     "_rdr", "extid", "wtsid", "refsrc", "_fb_noscript"):
        query.pop(tracking, None)
    new_query = urllib.parse.urlencode(query, doseq=True)
    return urllib.parse.urlunparse((
        "https",
        parsed.netloc.lower(),
        parsed.path,
        "",
        new_query,
        "",
    ))


def _unwrap_next_redirect(url):
    try:
        parsed = urlparse(url)
        if parsed.path in ("", "/"):
            qs = urllib.parse.parse_qs(parsed.query)
            next_vals = qs.get("next") or qs.get("next_url")
            if next_vals:
                candidate = urllib.parse.unquote(next_vals[0])
                if candidate.startswith(("http://", "https://")):
                    return candidate
    except Exception:
        pass
    return None


def _extract_canonical_from_html(body):
    if not body:
        return None

    m = re.search(
        r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)["\']',
        body, re.IGNORECASE
    )
    if m:
        candidate = html.unescape(m.group(1))
        if "/login" not in candidate and (
            "/share/" in candidate or "/reel/" in candidate or "/watch" in candidate or "/videos/" in candidate
        ):
            return candidate

    m = re.search(
        r'<meta[^>]+property=["\']og:url["\'][^>]+content=["\']([^"\']+)["\']',
        body, re.IGNORECASE
    )
    if m:
        candidate = html.unescape(m.group(1))
        if "/login" not in candidate:
            return candidate

    m = re.search(r'"ServerRedirect"\s*,\s*"([^"]+)"', body)
    if m:
        return html.unescape(m.group(1)).replace("\\/", "/")

    m = re.search(r'"redirect_url"\s*:\s*"([^"]+)"', body)
    if m:
        return html.unescape(m.group(1)).replace("\\/", "/")

    m = re.search(
        r'http-equiv=["\']refresh["\'][^>]+content=["\'][^;\'"]*;\s*url=([^"\']+)["\']',
        body, re.IGNORECASE
    )
    if m:
        return html.unescape(m.group(1))

    m = re.search(
        r'window\.location(?:\.href|\.replace)?\s*(?:=|\()\s*["\']([^"\']+)["\']',
        body
    )
    if m:
        return html.unescape(m.group(1)).replace("\\/", "/")

    m = re.search(
        r'https://(?:www\.|m\.|web\.)?facebook\.com/(?:reel|watch|videos|[^/"\']+/videos)/[^"\'\s<>]+',
        body
    )
    if m:
        return html.unescape(m.group(0))

    m = re.search(r'"video_id"\s*:\s*"(\d+)"', body)
    if m:
        return f"https://www.facebook.com/watch/?v={m.group(1)}"

    return None


def _is_canonical_video_url(url):
    try:
        parsed = urlparse(url)
        path = (parsed.path or "").lower()
        if "/share/" in path:
            return False
        if "/login" in path:
            return False
        if parsed.path in ("", "/"):
            return False
        if "/reel/" in path or "/watch" in path or "/videos/" in path or path.startswith("/video/"):
            return True
        if "fb.watch" in (parsed.hostname or ""):
            return True
        return False
    except Exception:
        return False


def resolve_facebook_share_url(url, max_hops=6):
    if not url:
        return url

    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = (parsed.path or "").lower()

    is_share_link = (
        "/share/" in path
        or host == "fb.watch"
    )
    if not is_share_link:
        return url

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Site": "none",
        "Upgrade-Insecure-Requests": "1",
    }

    cookie_jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(
        _NoRedirect,
        urllib.request.HTTPCookieProcessor(cookie_jar),
    )

    current = url

    for _hop in range(max_hops):
        unwrapped = _unwrap_next_redirect(current)
        if unwrapped:
            current = _clean_facebook_canonical_url(unwrapped)
            continue

        req = urllib.request.Request(current, headers=headers, method="GET")
        location = None
        body_text = None

        try:
            with opener.open(req, timeout=12) as resp:
                raw = resp.read(300_000)
                body_text = raw.decode("utf-8", errors="ignore")
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308):
                location = e.headers.get("Location")
            else:
                logger.warning(
                    "Facebook share resolution HTTP %s for %s",
                    e.code, current,
                )
                break
        except Exception as exc:
            logger.warning("Facebook share resolution failed for %s: %s", current, exc)
            break

        next_url = None

        if location:
            next_url = urllib.parse.urljoin(current, location)
        elif body_text:
            found = _extract_canonical_from_html(body_text)
            if found:
                next_url = urllib.parse.urljoin(current, found)

        if not next_url or next_url == current:
            break

        next_url = _clean_facebook_canonical_url(next_url)

        unwrapped = _unwrap_next_redirect(next_url)
        if unwrapped:
            next_url = _clean_facebook_canonical_url(unwrapped)

        if _is_canonical_video_url(next_url):
            logger.info("Resolved Facebook share URL: %s -> %s", url, next_url)
            return next_url

        current = next_url

    try:
        with yt_dlp.YoutubeDL({
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "extractor_retries": 1,
        }) as ydl:
            info = ydl.extract_info(url, download=False)
            webpage_url = (info or {}).get("webpage_url")
            if webpage_url and _is_canonical_video_url(webpage_url):
                logger.info("Resolved Facebook share URL via yt-dlp: %s -> %s", url, webpage_url)
                return _clean_facebook_canonical_url(webpage_url)
    except Exception as exc:
        logger.debug("yt-dlp resolution fallback failed for %s: %s", url, exc)

    return url


# ==========================================
# IN-MEMORY CACHES (bounded)
# ==========================================

MEDIA_INFO_CACHE = {}
URL_CACHE = {}
CACHE_LOCK = threading.Lock()
MEDIA_INFO_TTL = 300
URL_CACHE_TTL = 120
MAX_CACHE_ENTRIES = 500


def _cache_get(cache, key, ttl):
    now = time.time()
    with CACHE_LOCK:
        entry = cache.get(key)
        if entry and now - entry["at"] < ttl:
            return entry["data"]
        if entry:
            cache.pop(key, None)
    return None


def _cache_set(cache, key, data):
    with CACHE_LOCK:
        cache[key] = {"at": time.time(), "data": data}
        if len(cache) > MAX_CACHE_ENTRIES:
            oldest_key = min(cache.items(), key=lambda kv: kv[1]["at"])[0]
            cache.pop(oldest_key, None)


# ==========================================
# FACEBOOK EXTRACTION AND FORMAT HELPERS
# ==========================================

def is_network_error_text(message):
    msg = (message or "").lower()
    network_signals = (
        "timed out", "timeout", "connection reset", "connection refused",
        "connection aborted", "remote end closed", "network is unreachable",
        "temporary failure in name resolution", "nodename nor servname",
        "getaddrinfo failed", "ssl", "unable to download", "read error",
        "incompleteread", "stalled", "bad network",
    )
    return any(sig in msg for sig in network_signals)


def is_ffmpeg_error_text(message):
    msg = (message or "").lower()
    return "ffmpeg" in msg and (
        "not installed" in msg or "not found" in msg
        or "missing" in msg or "not available" in msg
    )


def facebook_error_message(error):
    message = str(error).lower()

    if is_ffmpeg_error_text(message):
        return "FFmpeg is not installed on the server, so video and audio cannot be merged."

    if (
        "no video found" in message
        or "check if this post is accessible" in message
        or "you must log in" in message
        or "login required" in message
        or "requires authentication" in message
        or "not available to you" in message
    ):
        return (
            "This Facebook link is private or restricted. "
            "Only publicly visible Facebook videos, reels, and page posts can be downloaded."
        )

    if "private" in message or "unavailable" in message or "not found" in message:
        return (
            "This Facebook content is private, unavailable, or may have been removed. "
            "Only publicly visible videos and reels can be downloaded."
        )

    if "unsupported url" in message:
        return "This Facebook link format is not supported."

    if is_network_error_text(message):
        return "Download stopped as a result of bad network."

    if "exceeds the maximum file size" in message or "size limit" in message:
        return "This file exceeds PlentyHelp's current 100 MB download limit."

    if "no audio stream" in message or "no audio" in message:
        return "No compatible audio stream is available for this video."

    if "no video stream" in message or "no video" in message:
        return "No compatible video stream is available for this selection."

    if "requested format is not available" in message or "requested format not available" in message:
        return "The selected quality is no longer available. Please process the link again."

    if "merge" in message or "merging" in message:
        return "The audio and video streams could not be merged. Please try another quality."

    return "We couldn't process this Facebook link. Check that it is accessible and try again."


def facebook_base_options():
    """
    Infinite-patience network options.
    yt-dlp retries forever on flaky connections, resuming fragments and
    never giving up on a bad network until the download finishes.
    """
    options = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 60,
        "retries": float("inf"),
        "fragment_retries": float("inf"),
        "extractor_retries": float("inf"),
        "retry_sleep_functions": {
            "http": lambda n: min(1 + n * 1.5, 15),
            "fragment": lambda n: min(1 + n * 1.0, 10),
            "extractor": lambda n: min(2 + n * 2.0, 20),
        },
        "continuedl": True,
        "cachedir": False,
    }
    cookie_file = os.environ.get("FACEBOOK_COOKIES_FILE")
    if cookie_file and os.path.isfile(cookie_file):
        options["cookiefile"] = cookie_file
    return options


def _has_video(item):
    return item.get("vcodec") not in (None, "none")


def _has_audio(item):
    return item.get("acodec") not in (None, "none")


def _codec_preference(item):
    vcodec = (item.get("vcodec") or "").lower()
    acodec = (item.get("acodec") or "").lower()
    score = 0
    if vcodec and not (vcodec.startswith("avc1") or "h264" in vcodec):
        score += 2
    if acodec and not (acodec.startswith("mp4a") or "aac" in acodec):
        score += 2
    return score


def _is_universal_h264_aac(vcodec, acodec):
    v = (vcodec or "").lower()
    a = (acodec or "").lower()
    v_ok = v.startswith("avc1") or "h264" in v
    a_ok = a.startswith("mp4a") or "aac" in a
    return v_ok and a_ok


def classify_format(item):
    has_video = _has_video(item)
    has_audio = _has_audio(item)
    if has_video and has_audio:
        return "audio_video", "Audio & Video"
    if has_video:
        return "video_only", "Video only (no audio)"
    if has_audio:
        return "audio_only", "Audio only"
    return None, None


def displayed_video_height(item):
    width = item.get("width")
    height = item.get("height")
    dimensions = [d for d in (width, height) if isinstance(d, (int, float)) and d > 0]
    if not dimensions:
        return None
    return int(round(min(dimensions)))


def estimate_filesize(item, duration):
    size = item.get("filesize") or item.get("filesize_approx")
    if size and size > 0:
        return int(size)
    if not duration or duration <= 0:
        return None
    bitrate_kbps = item.get("tbr") or item.get("abr")
    if not bitrate_kbps or bitrate_kbps <= 0:
        return None
    return int(round(bitrate_kbps * 1000 / 8 * float(duration)))


def serialize_format(item, duration=None):
    kind, label = classify_format(item)
    if not kind:
        return None

    height = item.get("height")
    width = item.get("width")
    displayed_height = displayed_video_height(item) if kind in ("audio_video", "video_only") else None
    abr = item.get("abr")
    tbr = item.get("tbr")
    filesize = estimate_filesize(item, duration)

    if kind == "audio_only":
        if abr:
            quality = f"{round(abr)} kbps"
        elif tbr:
            quality = f"{round(tbr)} kbps"
        else:
            quality = item.get("format_note") or item.get("ext") or "Audio"
    else:
        if displayed_height:
            quality = f"{displayed_height}p"
        elif height:
            quality = f"{height}p"
        elif tbr:
            quality = f"{round(tbr)} kbps"
        else:
            quality = item.get("format_note") or item.get("ext") or "Original"

    return {
        "format_id": str(item.get("format_id")),
        "ext": item.get("ext") or "unknown",
        "height": height,
        "width": width,
        "displayed_height": displayed_height,
        "abr": abr,
        "tbr": tbr,
        "quality": quality,
        "filesize": filesize,
        "media_type": kind,
        "media_label": label,
        "has_video": kind in ("audio_video", "video_only"),
        "has_audio": kind in ("audio_video", "audio_only"),
        "vcodec": item.get("vcodec"),
        "acodec": item.get("acodec"),
    }


def _format_sort_key(f):
    codec_bonus = -_codec_preference(f)
    if f["media_type"] == "audio_video":
        return (3, f.get("displayed_height") or 0, codec_bonus, f.get("tbr") or 0)
    if f["media_type"] == "video_only":
        return (2, f.get("displayed_height") or 0, codec_bonus, f.get("tbr") or 0)
    return (1, f.get("abr") or f.get("tbr") or 0, codec_bonus, 0)


@require_POST
def fetch_media_info(request):
    media_url = request.POST.get("url", "").strip()
    if not media_url or len(media_url) > 2048 or not is_valid_facebook_url(media_url):
        return JsonResponse({"success": False, "error": "Please enter a valid Facebook URL."}, status=400)

    media_url = resolve_facebook_share_url(media_url)

    cached = _cache_get(MEDIA_INFO_CACHE, media_url, MEDIA_INFO_TTL)
    if cached is not None:
        return JsonResponse(cached)

    try:
        with yt_dlp.YoutubeDL({**facebook_base_options(), "skip_download": True}) as ydl:
            info = ydl.extract_info(media_url, download=False)

        if not info:
            return JsonResponse({"success": False, "error": "Facebook returned no media information."}, status=422)

        duration = info.get("duration") or 0
        raw_formats = info.get("formats") or []
        formats = []
        seen = set()

        for item in raw_formats:
            serialized = serialize_format(item, duration=duration)
            if not serialized:
                continue
            if serialized["format_id"] in seen:
                continue
            seen.add(serialized["format_id"])
            formats.append(serialized)

        has_any_video = any(f["has_video"] for f in formats)
        has_any_audio = any(f["has_audio"] for f in formats)

        audio_streams = sorted(
            (f for f in formats if f["has_audio"] and f["media_type"] != "audio_video"),
            key=lambda f: (f.get("abr") or f.get("tbr") or 0, -_codec_preference(f)),
            reverse=True,
        )
        if audio_streams:
            aac_streams = [f for f in audio_streams if _codec_preference(f) == 0]
            other_streams = [f for f in audio_streams if _codec_preference(f) != 0]
            best_aac_br = (aac_streams[0].get("abr") or aac_streams[0].get("tbr") or 0) if aac_streams else 0
            best_other_br = (other_streams[0].get("abr") or other_streams[0].get("tbr") or 0) if other_streams else 0
            if aac_streams and (best_aac_br >= best_other_br * 0.75 or not other_streams):
                audio_streams = aac_streams + other_streams
            else:
                audio_streams.sort(
                    key=lambda f: (1 if _codec_preference(f) == 0 else 0, f.get("abr") or f.get("tbr") or 0),
                    reverse=True,
                )

        best_audio = audio_streams[0] if audio_streams else None
        best_audio_size = best_audio.get("filesize") if best_audio else None

        combined_list = []

        if has_any_video and has_any_audio:
            video_candidates = [f for f in formats if f["has_video"]]
            video_candidates.sort(
                key=lambda f: (
                    f.get("displayed_height") or 0,
                    -_codec_preference(f),
                    f.get("tbr") or 0,
                ),
                reverse=True,
            )
            best_video = video_candidates[0]

            best_combined_size = None
            if best_video.get("filesize"):
                best_combined_size = best_video["filesize"] + (best_audio_size or 0)

            combined_list.append({
                "format_id": "__best_combined__",
                "ext": "mp4",
                "height": best_video.get("height"),
                "width": best_video.get("width"),
                "displayed_height": best_video.get("displayed_height"),
                "abr": best_audio.get("abr") if best_audio else None,
                "tbr": None,
                "quality": "Best Available",
                "filesize": best_combined_size,
                "media_type": "audio_video",
                "media_label": "Audio & Video (merged)",
                "has_video": True,
                "has_audio": True,
                "is_best_combined": True,
                "is_merged": True,
                "vcodec": best_video.get("vcodec"),
                "acodec": best_audio.get("acodec") if best_audio else None,
            })

            seen_heights = set()
            video_only_for_merge = sorted(
                (f for f in formats if f["media_type"] == "video_only"),
                key=_format_sort_key,
                reverse=True,
            )
            for vf in video_only_for_merge:
                h = vf.get("displayed_height")
                if h is None or h in seen_heights:
                    continue
                seen_heights.add(h)
                merged_size = None
                if vf.get("filesize") is not None:
                    merged_size = vf["filesize"] + (best_audio_size or 0)
                combined_list.append({
                    "format_id": vf["format_id"],
                    "ext": "mp4",
                    "height": vf.get("height"),
                    "width": vf.get("width"),
                    "displayed_height": h,
                    "abr": best_audio.get("abr") if best_audio else None,
                    "tbr": vf.get("tbr"),
                    "quality": f"{h}p",
                    "filesize": merged_size,
                    "media_type": "video_only",
                    "media_label": "Video + Audio (merged)",
                    "has_video": True,
                    "has_audio": True,
                    "is_merged": True,
                    "vcodec": vf.get("vcodec"),
                    "acodec": best_audio.get("acodec") if best_audio else None,
                })

        progressive = sorted(
            (f for f in formats if f["media_type"] == "audio_video"),
            key=_format_sort_key,
            reverse=True,
        )
        seen_heights = set()
        for f in progressive:
            h = f.get("displayed_height")
            if h in seen_heights:
                continue
            seen_heights.add(h)
            combined_list.append(f)

        video_only_list = []
        seen_heights = set()
        for vf in sorted(
            (f for f in formats if f["media_type"] == "video_only"),
            key=_format_sort_key,
            reverse=True,
        ):
            h = vf.get("displayed_height")
            if h is None or h in seen_heights:
                continue
            seen_heights.add(h)
            video_only_list.append({
                **vf,
                "media_type": "video_only_silent",
                "media_label": "Video only (no audio)",
            })

        audio_only_list = []
        seen_bitrates = set()
        for af in audio_streams:
            br = af.get("abr") or af.get("tbr")
            key = round(br) if br else None
            if key is not None and key in seen_bitrates:
                continue
            if key is not None:
                seen_bitrates.add(key)
            audio_only_list.append(af)

        combined_list = combined_list[:30]
        video_only_list = video_only_list[:20]
        audio_only_list = audio_only_list[:10]

        payload = {
            "success": True,
            "media": {
                "title": info.get("title") or "Facebook media",
                "thumbnail": info.get("thumbnail"),
                "duration": duration or None,
                "uploader": info.get("uploader") or info.get("channel") or "",
                "webpage_url": info.get("webpage_url") or media_url,
                "formats": combined_list,
                "video_only_formats": video_only_list,
                "audio_only_formats": audio_only_list,
            },
        }

        _cache_set(MEDIA_INFO_CACHE, media_url, payload)
        return JsonResponse(payload)

    except yt_dlp.utils.DownloadError as error:
        logger.warning("Facebook extraction failed: %s", str(error)[:500])
        return JsonResponse({"success": False, "error": facebook_error_message(error)}, status=422)
    except Exception:
        logger.exception("Unexpected Facebook extraction error")
        return JsonResponse({"success": False, "error": "Something went wrong while processing this link."}, status=500)


# ==========================================
# DOWNLOAD JOBS
# ==========================================

DOWNLOAD_JOBS = {}
DOWNLOAD_JOBS_LOCK = threading.Lock()
MAX_ACTIVE_FACEBOOK_DOWNLOADS = 2
MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024
JOB_TTL_SECONDS = 30 * 60

SLOW_SPEED_BYTES_PER_SEC = 60 * 1024
SLOW_SUSTAIN_SECONDS = 10
# Never abort for a stall. Warn only.
STALL_WARN_SECONDS = 30
# Truly dead connection only after 10 full minutes of zero progress.
HARD_STALL_ABORT_SECONDS = 600


def _job_update(job_id, **changes):
    with DOWNLOAD_JOBS_LOCK:
        job = DOWNLOAD_JOBS.get(job_id)
        if job:
            job.update(changes)
            job["updated_at"] = time.time()


def _clean_old_jobs():
    cutoff = time.time() - JOB_TTL_SECONDS
    with DOWNLOAD_JOBS_LOCK:
        expired = [
            jid for jid, job in DOWNLOAD_JOBS.items()
            if job.get("updated_at", 0) < cutoff and job.get("status") != "downloading"
        ]
        for jid in expired:
            job = DOWNLOAD_JOBS.pop(jid, {})
            path = job.get("filepath")
            directory = job.get("directory")
            if path and os.path.isfile(path):
                try:
                    os.remove(path)
                except OSError:
                    pass
            if directory and os.path.isdir(directory):
                try:
                    shutil.rmtree(directory, ignore_errors=True)
                except OSError:
                    pass


def _pick_closest_video_format(formats, target_displayed_height, allow_combined=False):
    candidates = []
    for f in formats:
        if not _has_video(f):
            continue
        if not allow_combined and _has_audio(f):
            continue
        dh = displayed_video_height(f)
        if dh is None:
            continue
        candidates.append((abs(dh - target_displayed_height), _codec_preference(f), f))

    if not candidates:
        return None

    exact = [c for c in candidates if c[0] == 0]
    if exact:
        exact.sort(key=lambda c: (c[1], -(c[2].get("tbr") or 0)))
        return exact[0][2]

    lower = [c for c in candidates if (displayed_video_height(c[2]) or 0) <= target_displayed_height]
    if lower:
        lower.sort(key=lambda c: (c[0], c[1], -(c[2].get("tbr") or 0)))
        return lower[0][2]

    candidates.sort(key=lambda c: (c[0], c[1], -(c[2].get("tbr") or 0)))
    return candidates[0][2]


def _pick_best_audio_format(formats):
    audio_candidates = [f for f in formats if _has_audio(f) and not _has_video(f)]
    if not audio_candidates:
        audio_candidates = [f for f in formats if _has_audio(f)]
    if not audio_candidates:
        return None

    def _rank(f):
        br = f.get("abr") or f.get("tbr") or 0
        aac_bonus = 1 if _codec_preference(f) == 0 else 0
        return (aac_bonus, br)

    audio_candidates.sort(key=_rank, reverse=True)
    return audio_candidates[0]


def _build_selector(info, selected_format_id, requested_type, requested_height):
    raw_formats = info.get("formats") or []
    by_id = {str(f.get("format_id")): f for f in raw_formats if f.get("format_id") is not None}

    best_audio = _pick_best_audio_format(raw_formats)
    best_audio_id = str(best_audio.get("format_id")) if best_audio and best_audio.get("format_id") else None

    def _audio_only_selector():
        if selected_format_id and selected_format_id in by_id and _has_audio(by_id[selected_format_id]):
            return f"{selected_format_id}/bestaudio[acodec^=mp4a]/bestaudio/best"
        if best_audio_id:
            return f"{best_audio_id}/bestaudio[acodec^=mp4a]/bestaudio/best"
        return "bestaudio[acodec^=mp4a]/bestaudio/best"

    def _silent_video_selector():
        chosen = None
        if selected_format_id and selected_format_id in by_id and _has_video(by_id[selected_format_id]):
            chosen = by_id[selected_format_id]
        elif requested_height:
            chosen = _pick_closest_video_format(raw_formats, requested_height, allow_combined=False)
        if chosen and chosen.get("format_id"):
            fid = str(chosen.get("format_id"))
            return f"{fid}/bestvideo[ext=mp4]/bestvideo/best"
        if requested_height:
            h = int(requested_height)
            return (
                f"bestvideo[height<={h}][ext=mp4]/bestvideo[height<={h}]/bestvideo[ext=mp4]/bestvideo/best"
            )
        return "bestvideo[ext=mp4]/bestvideo/best"

    def _merged_selector():
        chosen_video = None
        if selected_format_id and selected_format_id in by_id and _has_video(by_id[selected_format_id]):
            f = by_id[selected_format_id]
            if _has_audio(f):
                return f"{selected_format_id}/best"
            chosen_video = f
        elif requested_height:
            chosen_video = _pick_closest_video_format(raw_formats, requested_height, allow_combined=True)

        if chosen_video is None:
            if requested_height:
                h = int(requested_height)
                return (
                    f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]"
                    f"/bestvideo[height<={h}][ext=mp4]+bestaudio"
                    f"/bestvideo[height<={h}]+bestaudio"
                    f"/best[height<={h}]/best"
                )
            return (
                "bestvideo[ext=mp4]+bestaudio[ext=m4a]"
                "/bestvideo[ext=mp4]+bestaudio"
                "/bestvideo+bestaudio/best"
            )

        vid = str(chosen_video.get("format_id"))
        if _has_audio(chosen_video):
            return f"{vid}/best"
        if best_audio_id:
            return f"{vid}+{best_audio_id}/{vid}+bestaudio[ext=m4a]/{vid}+bestaudio/best"
        return f"{vid}+bestaudio[ext=m4a]/{vid}+bestaudio/best"

    if requested_type == "audio_only":
        return _audio_only_selector(), "bestaudio[acodec^=mp4a]/bestaudio/best"

    if requested_type == "video_only_silent":
        return _silent_video_selector(), "bestvideo[ext=mp4]/bestvideo/best"

    if selected_format_id == "__best_combined__":
        return _merged_selector(), "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best"

    return _merged_selector(), "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best"


def _find_final_file(directory):
    candidates = []
    for name in os.listdir(directory):
        full = os.path.join(directory, name)
        if not os.path.isfile(full):
            continue
        if name.endswith((".part", ".ytdl", ".temp", ".tmp")):
            continue
        if re.search(r"\.f\d+\.", name):
            continue
        if name.endswith((".m4a", ".mp3", ".mp4", ".webm", ".mkv", ".mov", ".opus", ".ogg")):
            candidates.append(full)
    if not candidates:
        for name in os.listdir(directory):
            full = os.path.join(directory, name)
            if os.path.isfile(full) and not name.endswith((".part", ".ytdl", ".temp", ".tmp")):
                candidates.append(full)
    if not candidates:
        return None
    return max(candidates, key=os.path.getmtime)


def _universal_mp4_args(target_video_kbps=None):
    args = [
        "-c:v", "libx264",
        "-profile:v", "main",
        "-level", "4.1",
        "-pix_fmt", "yuv420p",
        "-preset", "ultrafast",
        "-threads", "0",
    ]
    if target_video_kbps and target_video_kbps > 0:
        bitrate = int(target_video_kbps)
        maxrate = int(bitrate * 1.5)
        bufsize = int(bitrate * 3)
        args += [
            "-b:v", f"{bitrate}k",
            "-maxrate", f"{maxrate}k",
            "-bufsize", f"{bufsize}k",
        ]
    else:
        args += ["-crf", "24"]

    args += [
        "-c:a", "aac",
        "-b:a", "128k",
        "-ar", "44100",
        "-ac", "2",
        "-movflags", "+faststart",
    ]
    return args


def _remux_fast_args():
    return ["-c", "copy", "-movflags", "+faststart"]


def _parse_ffmpeg_progress_time(line):
    m = re.search(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)", line or "")
    if not m:
        return None
    h, mnt, s = m.groups()
    return int(h) * 3600 + int(mnt) * 60 + float(s)


def _run_ffmpeg_with_progress(job_id, ffmpeg_args, total_duration, stage_prefix):
    try:
        proc = subprocess.Popen(
            ffmpeg_args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
    except FileNotFoundError:
        raise yt_dlp.utils.DownloadError("FFmpeg is not installed on the server.")

    last_emit = 0.0
    try:
        for raw_line in proc.stderr:
            line = raw_line.strip()
            if not line:
                continue
            t = _parse_ffmpeg_progress_time(line)
            if t is None or not total_duration or total_duration <= 0:
                continue
            now = time.time()
            if now - last_emit < 0.35:
                continue
            last_emit = now
            pct = min(99.0, max(0.0, (t / float(total_duration)) * 100.0))
            remaining = max(0.0, float(total_duration) - t)
            _job_update(
                job_id,
                status="processing",
                stage=stage_prefix,
                percent=round(pct, 1),
                eta=round(remaining, 1),
                speed=None,
                downloaded_bytes=int(t * 1024),
                total_bytes=int(float(total_duration) * 1024),
            )
    finally:
        proc.wait()

    return proc.returncode == 0


def _run_facebook_download(job_id, owner, media_url, format_id, title, requested_type, requested_height):
    directory = tempfile.mkdtemp(prefix="plentyhelp-fb-")
    _job_update(
        job_id,
        directory=directory,
        status="downloading",
        stage="Starting download",
        percent=0,
        network_slow=False,
        network_error=False,
    )
    try:
        media_url = resolve_facebook_share_url(media_url)

        with yt_dlp.YoutubeDL({**facebook_base_options(), "skip_download": True}) as ydl:
            info = ydl.extract_info(media_url, download=False)

        duration = float(info.get("duration") or 0)
        raw_formats = info.get("formats") or []
        formats_by_id = {}
        serialized_formats = []
        for f in raw_formats:
            s = serialize_format(f, duration=info.get("duration"))
            if not s:
                continue
            formats_by_id[s["format_id"]] = s
            serialized_formats.append(s)

        selected = formats_by_id.get(format_id)

        if requested_type not in {"audio_video", "video_only", "audio_only", "video_only_silent"}:
            requested_type = "audio_video"

        if requested_type == "audio_only":
            if not any(f["has_audio"] for f in serialized_formats):
                raise yt_dlp.utils.DownloadError("No audio stream is available for this video.")
        elif requested_type == "video_only_silent":
            if not any(f["has_video"] for f in serialized_formats):
                raise yt_dlp.utils.DownloadError("No video stream is available for this video.")
        else:
            if not any(f["has_video"] for f in serialized_formats):
                raise yt_dlp.utils.DownloadError("No video stream is available for this video.")
            if format_id == "__best_combined__" and not any(f["has_audio"] for f in serialized_formats):
                raise yt_dlp.utils.DownloadError("No audio stream is available to merge with the video.")

        if not requested_height and selected and selected.get("displayed_height"):
            requested_height = selected["displayed_height"]

        format_selector, fallback_selector = _build_selector(info, format_id, requested_type, requested_height)

        logger.info(
            "Facebook job %s selector=%s type=%s height=%s",
            job_id, format_selector, requested_type, requested_height,
        )

        audio_pool = sorted(
            (f for f in serialized_formats if f["has_audio"] and f["media_type"] != "audio_video"),
            key=lambda f: (f.get("abr") or f.get("tbr") or 0, -_codec_preference(f)),
            reverse=True,
        )
        best_audio_size = audio_pool[0]["filesize"] if audio_pool and audio_pool[0].get("filesize") else 0

        expected_total = None
        if requested_type == "audio_only":
            if selected and selected.get("filesize"):
                expected_total = selected["filesize"]
        elif requested_type == "video_only_silent":
            if selected and selected.get("filesize"):
                expected_total = selected["filesize"]
        else:
            if selected and selected.get("filesize"):
                expected_total = selected["filesize"] + best_audio_size
            elif format_id == "__best_combined__":
                video_candidates = [f for f in serialized_formats if f["has_video"]]
                video_candidates.sort(
                    key=lambda f: (
                        f.get("displayed_height") or 0,
                        -_codec_preference(f),
                        f.get("tbr") or 0,
                    ),
                    reverse=True,
                )
                best_video = video_candidates[0] if video_candidates else None
                if best_video and best_video.get("filesize"):
                    expected_total = best_video["filesize"] + best_audio_size

        if expected_total:
            _job_update(job_id, total_bytes=expected_total)

        net_state = {
            "last_bytes": 0,
            "last_activity_at": time.time(),
            "slow_since": None,
            "slow_flagged": False,
        }

        def progress_hook(data):
            status = data.get("status")
            now = time.time()
            downloaded = int(data.get("downloaded_bytes") or 0)
            total = int(data.get("total_bytes") or data.get("total_bytes_estimate") or 0)
            speed = data.get("speed")
            eta = data.get("eta")

            if downloaded > MAX_DOWNLOAD_BYTES:
                raise yt_dlp.utils.DownloadError("The download exceeds the 100 MB size limit.")

            if status == "downloading":
                if downloaded > net_state["last_bytes"]:
                    net_state["last_bytes"] = downloaded
                    net_state["last_activity_at"] = now
                idle_for = now - net_state["last_activity_at"]

                # Warn, do NOT abort, on stall
                if idle_for >= STALL_WARN_SECONDS and not net_state["slow_flagged"]:
                    net_state["slow_flagged"] = True
                    _job_update(job_id, network_slow=True, stage="Network is weak — still trying, please wait...")

                # Only a truly dead connection after 10 full minutes gets retried fresh
                if idle_for >= HARD_STALL_ABORT_SECONDS:
                    raise yt_dlp.utils.DownloadError("stalled: retrying whole download")

                is_slow_now = (speed is not None and 0 < speed < SLOW_SPEED_BYTES_PER_SEC)
                if is_slow_now:
                    if net_state["slow_since"] is None:
                        net_state["slow_since"] = now
                    elif (now - net_state["slow_since"]) >= SLOW_SUSTAIN_SECONDS:
                        if not net_state["slow_flagged"]:
                            net_state["slow_flagged"] = True
                            _job_update(job_id, network_slow=True)
                else:
                    net_state["slow_since"] = None

                display_total = None
                if requested_type in ("audio_video", "video_only"):
                    display_total = expected_total or (total or None)
                else:
                    display_total = total or expected_total or None

                percent = None
                if display_total and display_total > 0:
                    pct = downloaded * 100 / display_total
                    percent = round(min(pct, 99.0), 1)
                elif total and total > 0:
                    percent = round(min(downloaded * 100 / total, 99.0), 1)

                stage = "Fetching media"
                if net_state["slow_flagged"]:
                    stage = "Network is weak — still fetching, please wait..."

                _job_update(
                    job_id,
                    status="downloading",
                    stage=stage,
                    downloaded_bytes=downloaded,
                    total_bytes=display_total,
                    percent=percent,
                    speed=speed,
                    eta=eta,
                    network_slow=net_state["slow_flagged"],
                )
            elif status == "finished":
                display_total = expected_total or (total or downloaded or None)
                _job_update(
                    job_id,
                    status="processing",
                    stage="Preparing your file...",
                    downloaded_bytes=downloaded,
                    total_bytes=display_total,
                    percent=None,
                    speed=None,
                    eta=None,
                )

        output_template = os.path.join(directory, "%(id)s.%(ext)s")
        options = {
            **facebook_base_options(),
            "format": format_selector,
            "outtmpl": output_template,
            "restrictfilenames": True,
            "windowsfilenames": True,
            "max_filesize": MAX_DOWNLOAD_BYTES,
            "progress_hooks": [progress_hook],
            "merge_output_format": "mp4" if requested_type != "audio_only" else None,
            "postprocessors": [],
        }

        if requested_type == "video_only_silent":
            options["merge_output_format"] = None

        # Retry forever on network errors; only give up on true fatal errors
        attempt = 0
        while True:
            attempt += 1
            try:
                with yt_dlp.YoutubeDL(options) as ydl:
                    ydl.extract_info(media_url, download=True)
                break
            except yt_dlp.utils.DownloadError as attempt_error:
                error_text = str(attempt_error).lower()

                # Fatal errors — do not retry
                if is_ffmpeg_error_text(error_text):
                    raise
                if any(tag in error_text for tag in (
                    "no video found", "requires authentication", "private",
                    "unsupported url", "exceeds the maximum file size",
                )):
                    raise

                # Format unavailable → fall back once, then continue retry loop
                format_problem = (
                    "requested format is not available" in error_text
                    or "requested format not available" in error_text
                    or "no video formats found" in error_text
                    or "no audio formats found" in error_text
                )
                if format_problem and format_selector != fallback_selector:
                    logger.warning(
                        "Facebook format %s unavailable for job %s; falling back to %s",
                        format_selector, job_id, fallback_selector,
                    )
                    _job_update(
                        job_id,
                        stage="That quality is no longer available; retrying with the best available format",
                        percent=0,
                        downloaded_bytes=0,
                        total_bytes=None,
                        speed=None,
                        eta=None,
                    )
                    for name in os.listdir(directory):
                        partial = os.path.join(directory, name)
                        if os.path.isfile(partial):
                            try:
                                os.remove(partial)
                            except OSError:
                                pass
                    options["format"] = fallback_selector
                    format_selector = fallback_selector
                    continue

                # Network / stall / transient error → wait and retry
                wait_seconds = min(3 + attempt * 2, 20)
                logger.warning(
                    "Facebook job %s network error on attempt %d: %s — retrying in %ds",
                    job_id, attempt, str(attempt_error)[:200], wait_seconds,
                )
                _job_update(
                    job_id,
                    status="downloading",
                    stage=f"Network is weak — retrying ({attempt})…",
                    network_slow=True,
                    speed=None,
                    eta=None,
                )
                time.sleep(wait_seconds)
                continue

        filepath = _find_final_file(directory)
        if not filepath or not os.path.isfile(filepath):
            raise yt_dlp.utils.DownloadError("yt-dlp did not produce a downloadable file.")

        if requested_type in ("audio_video", "video_only", "video_only_silent"):
            _job_update(
                job_id,
                status="processing",
                stage="Finalizing your video — please wait...",
                percent=0,
                speed=None,
                eta=None,
            )

            target_kbps = None
            if selected and selected.get("tbr"):
                target_kbps = max(150, int(selected["tbr"]) - 128)
            elif selected and selected.get("filesize") and info.get("duration"):
                kbps = (selected["filesize"] * 8) / float(info["duration"]) / 1000.0
                target_kbps = max(150, int(kbps - 128))

            normalized_path = os.path.join(directory, "_native_" + os.path.basename(filepath))
            if not normalized_path.lower().endswith(".mp4"):
                normalized_path += ".mp4"

            already_universal = False
            try:
                if selected:
                    if selected.get("media_type") == "audio_video":
                        already_universal = _is_universal_h264_aac(selected.get("vcodec"), selected.get("acodec"))
                    elif selected.get("media_type") == "video_only":
                        already_universal = (selected.get("vcodec") or "").lower().startswith("avc1") or "h264" in (selected.get("vcodec") or "").lower()
                elif format_id == "__best_combined__":
                    best_v = max(
                        (f for f in serialized_formats if f["has_video"]),
                        key=lambda f: (f.get("displayed_height") or 0, f.get("tbr") or 0),
                        default=None,
                    )
                    best_a = audio_pool[0] if audio_pool else None
                    if best_v and best_a:
                        already_universal = _is_universal_h264_aac(best_v.get("vcodec"), best_a.get("acodec"))
            except Exception:
                already_universal = False

            if already_universal and requested_type != "video_only_silent":
                ffmpeg_args = ["ffmpeg", "-y", "-i", filepath] + _remux_fast_args() + [normalized_path]
                stage_text = "Finalizing your video — please wait..."
            else:
                if requested_type == "video_only_silent":
                    ffmpeg_args = [
                        "ffmpeg", "-y", "-i", filepath,
                        "-c:v", "libx264",
                        "-profile:v", "main",
                        "-level", "4.1",
                        "-pix_fmt", "yuv420p",
                        "-preset", "ultrafast",
                        "-threads", "0",
                    ]
                    if target_kbps:
                        ffmpeg_args += [
                            "-b:v", f"{target_kbps}k",
                            "-maxrate", f"{int(target_kbps * 1.5)}k",
                            "-bufsize", f"{int(target_kbps * 3)}k",
                        ]
                    else:
                        ffmpeg_args += ["-crf", "24"]
                    ffmpeg_args += ["-an", "-movflags", "+faststart", normalized_path]
                else:
                    ffmpeg_args = ["ffmpeg", "-y", "-i", filepath] + _universal_mp4_args(target_kbps) + [normalized_path]
                stage_text = "Finalizing your video — please wait..."

            ffmpeg_ok = _run_ffmpeg_with_progress(job_id, ffmpeg_args, duration, stage_text)
            if not ffmpeg_ok or not os.path.isfile(normalized_path) or os.path.getsize(normalized_path) == 0:
                logger.warning("FFmpeg native normalization failed for job %s", job_id)
            else:
                try:
                    os.remove(filepath)
                except OSError:
                    pass
                filepath = normalized_path

        size = os.path.getsize(filepath)
        if not size or size > MAX_DOWNLOAD_BYTES:
            raise yt_dlp.utils.DownloadError("The downloaded file is empty or exceeds the 100 MB limit.")

        ext = os.path.splitext(filepath)[1].lower()
        allowed_ext = {".mp4", ".m4a", ".mp3", ".webm", ".mkv", ".mov", ".opus", ".ogg"}
        if ext not in allowed_ext:
            raise yt_dlp.utils.DownloadError("The downloaded media format is not supported for delivery.")

        if requested_type == "audio_only" and ext in {".mp4", ".webm", ".mkv", ".mov"}:
            logger.warning("Audio-only request produced video container %s; retrying audio-only", ext)
            for name in os.listdir(directory):
                p = os.path.join(directory, name)
                if os.path.isfile(p):
                    try:
                        os.remove(p)
                    except OSError:
                        pass
            audio_options = {
                **options,
                "format": "bestaudio[acodec^=mp4a]/bestaudio/best",
                "merge_output_format": None,
            }
            with yt_dlp.YoutubeDL(audio_options) as ydl:
                ydl.extract_info(media_url, download=True)
            filepath = _find_final_file(directory)
            if not filepath:
                raise yt_dlp.utils.DownloadError("No audio stream is available for this video.")
            size = os.path.getsize(filepath)
            ext = os.path.splitext(filepath)[1].lower()

        safe_title = re.sub(r"[^A-Za-z0-9._-]+", "-", title or "facebook-media").strip("-._")[:80] or "facebook-media"
        filename = safe_title + ext

        _job_update(
            job_id,
            status="completed",
            stage="Ready to download",
            percent=100,
            downloaded_bytes=size,
            total_bytes=size,
            speed=None,
            eta=0,
            filepath=filepath,
            filename=filename,
            file_size=size,
            network_slow=net_state["slow_flagged"],
            network_error=False,
        )
        logger.info("Facebook job %s completed: %s (%d bytes)", job_id, filename, size)

    except Exception as error:
        logger.exception("Facebook download job %s failed", job_id)
        raw_msg = str(error)
        raw_lower = raw_msg.lower()
        is_ffmpeg = is_ffmpeg_error_text(raw_lower)
        friendly = facebook_error_message(error)
        # Only truly fatal errors reach here — never network errors (those are retried forever).
        _job_update(
            job_id,
            status="failed",
            stage="FFmpeg missing on server" if is_ffmpeg else "Download failed",
            error=friendly,
            network_error=False,
            speed=None,
            eta=None,
        )


# ==========================================
# HYBRID: BROWSER DIRECT DOWNLOAD + SERVER MERGE-FROM-URLS FALLBACK
# ==========================================

ACTIVE_MERGES = {}
ACTIVE_MERGES_LOCK = threading.Lock()
MAX_CONCURRENT_SERVER_MERGES = 2
MAX_MERGES_PER_SESSION = 1


@require_POST
def get_download_url(request):
    media_url = request.POST.get("url", "").strip()
    format_id = request.POST.get("format_id", "").strip()
    requested_height_raw = request.POST.get("displayed_height", "").strip()
    requested_height = int(requested_height_raw) if requested_height_raw.isdigit() else None

    if not media_url or len(media_url) > 2048 or not is_valid_facebook_url(media_url):
        return JsonResponse({"success": False, "error": "Please provide a valid Facebook URL."}, status=400)

    media_url = resolve_facebook_share_url(media_url)
    cache_key = f"{media_url}::{format_id}::{requested_height or ''}"

    cached = _cache_get(URL_CACHE, cache_key, URL_CACHE_TTL)
    if cached is not None:
        return JsonResponse(cached)

    try:
        opts = {**facebook_base_options(), "skip_download": True}
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(media_url, download=False)

        if not info:
            return JsonResponse({"success": False, "error": "Facebook returned no media information."}, status=422)

        raw_formats = info.get("formats") or []
        by_id = {}
        for f in raw_formats:
            fid = str(f.get("format_id") or "")
            if fid:
                by_id[fid] = f

        def _stream_payload(fmt):
            if not fmt:
                return None
            url = fmt.get("url")
            headers = fmt.get("http_headers") or {}
            if not url and fmt.get("fragments"):
                url = fmt["fragments"][0].get("url")
            if not url:
                return None
            return {
                "url": url,
                "http_headers": headers,
                "ext": fmt.get("ext") or "mp4",
                "vcodec": fmt.get("vcodec"),
                "acodec": fmt.get("acodec"),
                "filesize": fmt.get("filesize") or fmt.get("filesize_approx"),
            }

        best_audio = None
        for f in raw_formats:
            if _has_audio(f) and not _has_video(f):
                if not best_audio or (f.get("abr") or f.get("tbr") or 0) > (best_audio.get("abr") or best_audio.get("tbr") or 0):
                    best_audio = f

        def _find_video_for_height(target_h):
            candidates = []
            for f in raw_formats:
                if not _has_video(f):
                    continue
                dh = displayed_video_height(f)
                if dh is None:
                    continue
                candidates.append((abs(dh - target_h), _codec_preference(f), f))
            if not candidates:
                return None
            exact = [c for c in candidates if c[0] == 0]
            if exact:
                exact.sort(key=lambda c: (c[1], -(c[2].get("tbr") or 0)))
                return exact[0][2]
            lower = [c for c in candidates if (displayed_video_height(c[2]) or 0) <= target_h]
            if lower:
                lower.sort(key=lambda c: (c[0], c[1], -(c[2].get("tbr") or 0)))
                return lower[0][2]
            candidates.sort(key=lambda c: (c[0], c[1], -(c[2].get("tbr") or 0)))
            return candidates[0][2]

        payload = None

        if format_id == "__best_combined__":
            progressive = [f for f in raw_formats if _has_video(f) and _has_audio(f)]
            progressive.sort(key=lambda f: (displayed_video_height(f) or 0, f.get("tbr") or 0), reverse=True)
            if progressive:
                chosen = progressive[0]
                stream = _stream_payload(chosen)
                if stream:
                    payload = {"success": True, "mode": "single", "stream": stream, "needs_merge": False}
            if payload is None:
                best_video = None
                for f in raw_formats:
                    if _has_video(f):
                        if not best_video or (
                            (displayed_video_height(f) or 0, f.get("tbr") or 0)
                            > (displayed_video_height(best_video) or 0, best_video.get("tbr") or 0)
                        ):
                            best_video = f
                v_stream = _stream_payload(best_video) if best_video else None
                a_stream = _stream_payload(best_audio) if best_audio else None
                if not v_stream:
                    return JsonResponse({"success": False, "error": "No downloadable video stream found."}, status=422)
                payload = {"success": True, "mode": "merge", "video": v_stream, "audio": a_stream, "needs_merge": bool(a_stream)}
        else:
            fmt = by_id.get(format_id)
            if not fmt and requested_height:
                fmt = _find_video_for_height(requested_height)
            if not fmt:
                return JsonResponse({"success": False, "error": "Selected format is no longer available. Please process the link again."}, status=422)

            kind = classify_format(fmt)[0]
            stream = _stream_payload(fmt)
            if not stream:
                return JsonResponse({"success": False, "error": "Could not find a direct URL for this format."}, status=422)

            if kind == "video_only":
                a_stream = _stream_payload(best_audio) if best_audio else None
                payload = {"success": True, "mode": "merge", "video": stream, "audio": a_stream, "needs_merge": bool(a_stream)}
            elif kind == "audio_only":
                payload = {"success": True, "mode": "single", "stream": stream, "needs_merge": False}
            else:
                payload = {"success": True, "mode": "single", "stream": stream, "needs_merge": False}

        _cache_set(URL_CACHE, cache_key, payload)
        return JsonResponse(payload)

    except yt_dlp.utils.DownloadError as error:
        logger.warning("Facebook URL extraction failed: %s", str(error)[:500])
        return JsonResponse({"success": False, "error": facebook_error_message(error)}, status=422)
    except Exception:
        logger.exception("Unexpected Facebook URL extraction error")
        return JsonResponse({"success": False, "error": "Something went wrong while getting the file links."}, status=500)


@require_POST
def merge_urls(request):
    """
    Fast server-side fallback: FFmpeg merges direct CDN URLs with -c copy.
    Patient retry — up to 5 FFmpeg attempts. Never fails on bad network
    if FFmpeg can eventually read the URLs.
    """
    video_url = request.POST.get("video_url", "").strip()
    audio_url = request.POST.get("audio_url", "").strip()
    title = request.POST.get("title", "facebook-media").strip()

    if not video_url or not video_url.startswith(("http://", "https://")):
        return JsonResponse({"success": False, "error": "Missing or invalid video URL."}, status=400)
    if audio_url and not audio_url.startswith(("http://", "https://")):
        return JsonResponse({"success": False, "error": "Invalid audio URL."}, status=400)

    try:
        if not request.session.session_key:
            request.session.create()
        sess = request.session.session_key
    except Exception:
        sess = None

    acquired = False
    if sess:
        with ACTIVE_MERGES_LOCK:
            total_active = sum(ACTIVE_MERGES.values())
            if total_active >= MAX_CONCURRENT_SERVER_MERGES:
                return JsonResponse(
                    {"success": False, "error": "PlentyHelp is merging other files right now. Please try again in a few seconds."},
                    status=429,
                )
            if ACTIVE_MERGES.get(sess, 0) >= MAX_MERGES_PER_SESSION:
                return JsonResponse(
                    {"success": False, "error": "You already have a merge in progress. Please wait."},
                    status=429,
                )
            ACTIVE_MERGES[sess] = ACTIVE_MERGES.get(sess, 0) + 1
            acquired = True

    safe_title = re.sub(r"[^A-Za-z0-9._-]+", "-", title or "facebook-media").strip("-._")[:80] or "facebook-media"
    directory = tempfile.mkdtemp(prefix="plentyhelp-merge-")
    output_path = os.path.join(directory, "_merged.mp4")

    try:
        ffmpeg_args = ["ffmpeg", "-y", "-nostdin", "-loglevel", "error", "-i", video_url]
        if audio_url:
            ffmpeg_args += [
                "-i", audio_url,
                "-map", "0:v:0",
                "-map", "1:a:0",
                "-c", "copy",
                "-movflags", "+faststart",
                output_path,
            ]
        else:
            ffmpeg_args += ["-c", "copy", "-movflags", "+faststart", output_path]

        proc = None
        for merge_attempt in range(1, 6):
            try:
                proc = subprocess.run(ffmpeg_args, capture_output=True, text=True, timeout=180)
            except FileNotFoundError:
                shutil.rmtree(directory, ignore_errors=True)
                return JsonResponse({"success": False, "error": "FFmpeg is not installed on the server."}, status=500)
            except subprocess.TimeoutExpired:
                logger.warning("FFmpeg merge attempt %d timed out", merge_attempt)
                proc = None
                time.sleep(2)
                continue
            if proc.returncode == 0 and os.path.isfile(output_path) and os.path.getsize(output_path) > 0:
                break
            logger.warning("FFmpeg merge attempt %d failed: %s", merge_attempt, (proc.stderr or "")[-500:])
            if os.path.isfile(output_path):
                try:
                    os.remove(output_path)
                except OSError:
                    pass
            time.sleep(2 + merge_attempt)

        if proc is None or proc.returncode != 0 or not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
            shutil.rmtree(directory, ignore_errors=True)
            return JsonResponse({"success": False, "error": "Could not merge the streams on the server."}, status=422)

        size = os.path.getsize(output_path)
        response = FileResponse(
            open(output_path, "rb"),
            as_attachment=True,
            filename=f"{safe_title}.mp4",
            content_type="video/mp4",
        )

        def cleanup():
            try:
                if os.path.isfile(output_path):
                    os.remove(output_path)
                if os.path.isdir(directory):
                    shutil.rmtree(directory, ignore_errors=True)
            except OSError:
                pass

        response._resource_closers.append(cleanup)
        response["Content-Length"] = str(size)
        response["Cache-Control"] = "private, no-store"
        return response

    except Exception:
        logger.exception("Unexpected merge-urls error")
        shutil.rmtree(directory, ignore_errors=True)
        return JsonResponse({"success": False, "error": "Something went wrong while merging the file."}, status=500)
    finally:
        if acquired and sess:
            with ACTIVE_MERGES_LOCK:
                ACTIVE_MERGES[sess] = max(0, ACTIVE_MERGES.get(sess, 0) - 1)
                if ACTIVE_MERGES[sess] == 0:
                    ACTIVE_MERGES.pop(sess, None)


@require_POST
def download_facebook_media(request):
    _clean_old_jobs()

    media_url = request.POST.get("url", "").strip()
    format_id = request.POST.get("format_id", "").strip()
    requested_height_raw = request.POST.get("displayed_height", "").strip()
    requested_height = int(requested_height_raw) if requested_height_raw.isdigit() else None

    if not media_url or len(media_url) > 2048 or not is_valid_facebook_url(media_url):
        return JsonResponse({"success": False, "error": "Please provide a valid Facebook URL."}, status=400)

    media_url = resolve_facebook_share_url(media_url)

    if format_id != "__best_combined__" and not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", format_id):
        return JsonResponse({"success": False, "error": "Please select a valid format."}, status=400)

    requested_type = request.POST.get("media_type", "audio_video").strip()
    if requested_type not in {"audio_video", "video_only", "audio_only", "video_only_silent"}:
        requested_type = "audio_video"

    with DOWNLOAD_JOBS_LOCK:
        active = sum(
            1 for job in DOWNLOAD_JOBS.values()
            if job.get("status") in ("queued", "downloading", "processing")
        )
        if active >= MAX_ACTIVE_FACEBOOK_DOWNLOADS:
            return JsonResponse(
                {"success": False, "error": "PlentyHelp is processing other downloads. Please try again shortly."},
                status=429,
            )

    try:
        if not request.session.session_key:
            request.session.create()
        owner = request.session.session_key
    except Exception:
        try:
            request.session.flush()
            request.session.create()
            owner = request.session.session_key
        except Exception:
            logger.exception("Could not create session for Facebook download job")
            return JsonResponse(
                {"success": False, "error": "Session could not be created. Please refresh the page and try again."},
                status=500,
            )

    job_id = uuid.uuid4().hex

    with DOWNLOAD_JOBS_LOCK:
        DOWNLOAD_JOBS[job_id] = {
            "owner": owner,
            "status": "queued",
            "stage": "Queued",
            "percent": 0,
            "created_at": time.time(),
            "updated_at": time.time(),
            "network_slow": False,
            "network_error": False,
        }

    thread = threading.Thread(
        target=_run_facebook_download,
        args=(
            job_id,
            owner,
            media_url,
            format_id,
            request.POST.get("title", "Facebook media"),
            requested_type,
            requested_height,
        ),
        daemon=True,
    )
    thread.start()

    return JsonResponse({"success": True, "job_id": job_id})


def _owned_job(request, job_id):
    with DOWNLOAD_JOBS_LOCK:
        job = DOWNLOAD_JOBS.get(job_id)
        if not job or job.get("owner") != request.session.session_key:
            return None
        return dict(job)


@require_GET
def facebook_download_progress(request, job_id):
    job = _owned_job(request, job_id)
    if not job:
        return JsonResponse({"success": False, "error": "Download job not found or expired."}, status=404)
    return JsonResponse({
        "success": True,
        "status": job.get("status"),
        "stage": job.get("stage"),
        "percent": job.get("percent"),
        "downloaded_bytes": job.get("downloaded_bytes", 0),
        "total_bytes": job.get("total_bytes"),
        "speed": job.get("speed"),
        "eta": job.get("eta"),
        "error": job.get("error"),
        "network_slow": bool(job.get("network_slow")),
        "network_error": bool(job.get("network_error")),
    })


@require_GET
def facebook_download_file(request, job_id):
    job = _owned_job(request, job_id)
    if not job:
        return JsonResponse({"success": False, "error": "Download job not found or expired."}, status=404)
    if job.get("status") != "completed" or not job.get("filepath") or not os.path.isfile(job["filepath"]):
        return JsonResponse({"success": False, "error": "Your file is not ready yet."}, status=409)

    filepath = job["filepath"]
    directory = job.get("directory")

    ext = os.path.splitext(filepath)[1].lower()
    mime_map = {
        ".mp4": "video/mp4",
        ".webm": "video/webm",
        ".mkv": "video/x-matroska",
        ".mov": "video/quicktime",
        ".m4a": "audio/mp4",
        ".mp3": "audio/mpeg",
        ".opus": "audio/ogg",
        ".ogg": "audio/ogg",
    }
    content_type = mime_map.get(ext, "application/octet-stream")

    response = FileResponse(
        open(filepath, "rb"),
        as_attachment=True,
        filename=job.get("filename", "facebook-media.bin"),
        content_type=content_type,
    )

    def cleanup_download():
        try:
            if os.path.isfile(filepath):
                os.remove(filepath)
            if directory and os.path.isdir(directory):
                shutil.rmtree(directory, ignore_errors=True)
        except OSError:
            logger.warning("Could not clean up Facebook download temp directory")
        with DOWNLOAD_JOBS_LOCK:
            DOWNLOAD_JOBS.pop(job_id, None)

    response._resource_closers.append(cleanup_download)
    response["Content-Length"] = str(job.get("file_size", 0))
    response["Cache-Control"] = "private, no-store"
    return response