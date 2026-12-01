"""Downloads a PDF from a Google Drive link, for the Email Editor.

Only Google Drive file links are accepted, and the download address is built here from the
file's id, never taken from the link, so the server can only ever fetch from Google. The
download is anonymous: it works for files shared as "Anyone with the link". A file restricted
to an organisation or to named people answers with a sign-in page, which is reported as such
(the user can download the file and upload it instead).
"""

import re
from urllib.parse import parse_qs, unquote, urlparse

import httpx

MAX_BYTES = 20 * 1024 * 1024
TIMEOUT = httpx.Timeout(20.0, connect=10.0)
DOWNLOAD_URL = "https://drive.usercontent.google.com/download"
# Hosts a Drive file link can be on, and the only hosts a download may end up on.
LINK_HOSTS = {"drive.google.com", "docs.google.com"}
GOOGLE_SUFFIXES = (".google.com", ".googleusercontent.com")

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{15,}$")
_PATH_ID_RE = re.compile(r"/(?:file|document|presentation|spreadsheets)(?:/u/\d+)?/d/([A-Za-z0-9_-]+)")


class DriveLinkError(ValueError):
    """A problem the user can act on; the message is shown to them as it is."""


def file_id_from_link(link: str) -> str:
    """The Drive file id in a share link, or DriveLinkError. Accepts drive.google.com/file/d/<id>/view,
    drive.google.com/open?id=<id>, drive.google.com/uc?id=<id> and the /u/<n>/ forms of them."""
    text = (link or "").strip()
    if not text:
        raise DriveLinkError("Paste a Google Drive link.")
    if "://" not in text:
        text = "https://" + text
    parsed = urlparse(text)
    if parsed.scheme not in ("http", "https") or (parsed.hostname or "").lower() not in LINK_HOSTS:
        raise DriveLinkError("That is not a Google Drive link (drive.google.com/...).")
    if (parsed.hostname or "").lower() == "docs.google.com":
        raise DriveLinkError("That is a Google Docs/Sheets/Slides link. Use a link to a PDF file stored in Drive.")
    match = _PATH_ID_RE.search(parsed.path)
    file_id = match.group(1) if match else (parse_qs(parsed.query).get("id") or [""])[0]
    if not _ID_RE.match(file_id):
        if "/folders/" in parsed.path:
            raise DriveLinkError("That is a folder link. Open the PDF and copy its own link.")
        raise DriveLinkError("Could not find a file in that link. Copy the link to the PDF itself (Share > Copy link).")
    return file_id


def _filename(response: httpx.Response, file_id: str) -> str:
    disposition = response.headers.get("content-disposition", "")
    match = re.search(r"filename\*=UTF-8''([^;]+)", disposition, re.I) or re.search(r'filename="?([^";]+)"?', disposition, re.I)
    name = unquote(match.group(1)).strip() if match else ""
    name = "".join(c for c in name if c.isalnum() or c in " ._-()") or f"drive-{file_id}.pdf"
    return name if name.lower().endswith(".pdf") else name + ".pdf"


def _is_google(url: httpx.URL) -> bool:
    host = (url.host or "").lower()
    return host in LINK_HOSTS or host == "drive.usercontent.google.com" or host.endswith(GOOGLE_SUFFIXES)


def fetch_pdf(link: str, transport: httpx.BaseTransport | None = None) -> tuple[bytes, str]:
    """(pdf bytes, file name) for a Drive link. Raises DriveLinkError with a message for the user."""
    file_id = file_id_from_link(link)
    try:
        with httpx.Client(timeout=TIMEOUT, follow_redirects=True, transport=transport) as client:
            with client.stream("GET", DOWNLOAD_URL, params={"id": file_id, "export": "download", "confirm": "t"}) as response:
                if not _is_google(response.url):
                    raise DriveLinkError("Google redirected somewhere other than Google. The file was not downloaded.")
                if response.status_code in (401, 403):
                    raise DriveLinkError(_restricted())
                if response.status_code == 404:
                    raise DriveLinkError("Google Drive could not find that file. Check the link.")
                if response.status_code >= 400:
                    raise DriveLinkError(f"Google Drive returned an error ({response.status_code}). Try again, or upload the PDF.")
                declared = response.headers.get("content-length")
                if declared and declared.isdigit() and int(declared) > MAX_BYTES:
                    raise DriveLinkError("File is larger than 20 MB.")
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_BYTES:
                        raise DriveLinkError("File is larger than 20 MB.")
                name = _filename(response, file_id)
    except DriveLinkError:
        raise
    except httpx.HTTPError as exc:
        raise DriveLinkError("Could not reach Google Drive. Check the connection, or upload the PDF.") from exc
    data = bytes(body)
    if not data.startswith(b"%PDF"):
        # A restricted file answers 200 with a sign-in page, not an error status.
        if b"<html" in data[:2048].lower():
            raise DriveLinkError(_restricted())
        raise DriveLinkError("That link is not a PDF file.")
    return data, name


def _restricted() -> str:
    return (
        "Google Drive would not give the file without signing in. Set its sharing to \"Anyone with the link\" "
        "(viewer), or download the PDF and upload it here."
    )
