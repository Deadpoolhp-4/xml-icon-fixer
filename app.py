import html
import os
import re
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from flask import Flask, jsonify, render_template, request, send_from_directory
from werkzeug.utils import secure_filename

app = Flask(__name__)

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_FOLDER = BASE_DIR / "uploads"
OUTPUT_FOLDER = BASE_DIR / "outputs"
ICONIFY_URL_PATTERN = re.compile(
    r"https://api\.iconify\.design/"
    r"(?:[A-Za-z0-9._-]+:[A-Za-z0-9._-]+|[A-Za-z0-9._:-]+/[A-Za-z0-9._:-]+)"
    r"\.svg(?:\?[^\s\"'<>]*)?"
)
ALLOWED_EXTENSIONS = {".xml", ".drawio"}

UPLOAD_FOLDER.mkdir(exist_ok=True)
OUTPUT_FOLDER.mkdir(exist_ok=True)


class IconProcessingError(Exception):
    """Raised when icon conversion cannot be completed safely."""


def is_allowed_file(filename):
    return Path(filename).suffix.lower() in ALLOWED_EXTENSIONS


def validate_xml(content):
    try:
        ET.fromstring(content)
        return True, None
    except ET.ParseError as exc:
        return False, str(exc)


def extract_iconify_urls(content):
    seen = {}
    for match in ICONIFY_URL_PATTERN.finditer(content):
        raw_url = normalize_matched_url(match.group(0))
        seen.setdefault(raw_url, html.unescape(raw_url))
    return seen


def normalize_matched_url(raw_url):
    raw_url = re.sub(r"(?:&#(?:34|39);|&quot;|&apos;|&gt;|&lt;|/&gt;)+$", "", raw_url)
    raw_url = raw_url.rstrip("),")

    if raw_url.endswith(";") and not re.search(r"&(?:amp|quot|apos|lt|gt)$", raw_url):
        raw_url = raw_url[:-1]

    return raw_url


def fetch_svg(url, timeout=10):
    request_obj = Request(
        url,
        headers={
            "User-Agent": "xml-icon-fixer/1.0",
            "Accept": "image/svg+xml,text/plain;q=0.9,*/*;q=0.8",
        },
    )

    try:
        with urlopen(request_obj, timeout=timeout) as response:
            svg = response.read().decode("utf-8")
    except HTTPError as exc:
        raise IconProcessingError(f"Failed to fetch icon ({exc.code}) from {url}") from exc
    except URLError as exc:
        raise IconProcessingError(f"Failed to reach icon host for {url}: {exc.reason}") from exc

    svg = svg.strip()
    if not svg:
        raise IconProcessingError(f"Received an empty SVG payload from {url}")

    validate_svg_markup(svg, url)
    return svg


def validate_svg_markup(svg, source="icon response"):
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as exc:
        raise IconProcessingError(f"Fetched icon is not valid SVG XML for {source}") from exc

    if not root.tag.endswith("svg"):
        raise IconProcessingError(f"Fetched content is not an SVG document for {source}")


def svg_to_data_uri(svg):
    return f"data:image/svg+xml;utf8,{quote(svg, safe='')}"


def convert_icons(content, fetcher=fetch_svg):
    url_map = extract_iconify_urls(content)
    if not url_map:
        return content, 0

    replacements = {}
    for raw_url, decoded_url in url_map.items():
        svg = fetcher(decoded_url)
        validate_svg_markup(svg, decoded_url)
        replacements[raw_url] = html.escape(svg_to_data_uri(svg), quote=True)

    updated_content = content
    for raw_url, data_uri in replacements.items():
        updated_content = updated_content.replace(raw_url, data_uri)

    return updated_content, len(replacements)


def process_xml_content(content, fetcher=fetch_svg):
    if not content or not content.strip():
        raise IconProcessingError("XML content is empty.")

    valid, error = validate_xml(content)
    if not valid:
        raise IconProcessingError(f"Input XML is invalid: {error}")

    updated_content, replacements = convert_icons(content, fetcher=fetcher)

    valid, error = validate_xml(updated_content)
    if not valid:
        raise IconProcessingError(f"Processed XML is invalid: {error}")

    return updated_content, replacements


def create_output_filename(filename):
    safe_name = secure_filename(Path(filename).name)
    stem = Path(safe_name).stem or "diagram"
    suffix = Path(safe_name).suffix or ".xml"
    return f"{stem}_fixed_{uuid.uuid4().hex[:8]}{suffix}"


def save_processed_output(filename, content):
    output_name = create_output_filename(filename)
    output_path = OUTPUT_FOLDER / output_name
    output_path.write_text(content, encoding="utf-8")
    return output_name


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/upload", methods=["POST"])
def upload():
    files = [file for file in request.files.getlist("files") if file and file.filename]
    if not files:
        return jsonify({"error": "No files were uploaded."}), 400

    processed_files = []
    errors = []

    for incoming_file in files:
        original_name = Path(incoming_file.filename).name

        if not is_allowed_file(original_name):
            errors.append(
                {
                    "file": original_name,
                    "error": "Unsupported file type. Use .xml or .drawio files.",
                }
            )
            continue

        try:
            content = incoming_file.read().decode("utf-8")
        except UnicodeDecodeError:
            errors.append({"file": original_name, "error": "File must be UTF-8 encoded text."})
            continue

        try:
            updated_content, replacements = process_xml_content(content)
            output_name = save_processed_output(original_name, updated_content)
        except IconProcessingError as exc:
            errors.append({"file": original_name, "error": str(exc)})
            continue

        processed_files.append(
            {
                "file": original_name,
                "download_url": f"/download/{output_name}",
                "replacements": replacements,
            }
        )

    status_code = 200 if processed_files else 400
    return jsonify({"files": processed_files, "errors": errors}), status_code


@app.route("/process-text", methods=["POST"])
def process_text():
    data = request.get_json(silent=True) or {}
    xml_content = data.get("xml", "")

    try:
        updated_content, replacements = process_xml_content(xml_content)
    except IconProcessingError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify({"content": updated_content, "replacements": replacements})


@app.route("/download/<path:filename>")
def download(filename):
    safe_name = secure_filename(Path(filename).name)
    if not safe_name:
        return jsonify({"error": "Invalid filename."}), 400

    file_path = OUTPUT_FOLDER / safe_name
    if not file_path.exists():
        return jsonify({"error": "File not found."}), 404

    return send_from_directory(OUTPUT_FOLDER, safe_name, as_attachment=True)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
