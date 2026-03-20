import io

import pytest

import app as xml_icon_fixer


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(xml_icon_fixer, "OUTPUT_FOLDER", tmp_path)
    tmp_path.mkdir(exist_ok=True)
    xml_icon_fixer.app.config.update(TESTING=True)

    with xml_icon_fixer.app.test_client() as test_client:
        yield test_client


def test_extract_iconify_urls_preserves_html_escaped_query():
    content = (
        '<mxGraphModel><root><mxCell style="image=https://api.iconify.design/'
        'mdi/home.svg?color=%23fff&amp;width=24;"/></root></mxGraphModel>'
    )

    urls = xml_icon_fixer.extract_iconify_urls(content)

    assert list(urls.keys()) == [
        "https://api.iconify.design/mdi/home.svg?color=%23fff&amp;width=24"
    ]
    assert list(urls.values()) == [
        "https://api.iconify.design/mdi/home.svg?color=%23fff&width=24"
    ]


def test_extract_iconify_urls_supports_collection_colon_icon_names():
    content = (
        '<mxGraphModel><root><mxCell value="&lt;img src=&#39;https://api.iconify.design/'
        'lucide:landmark.svg?color=%23000000&#39;/&gt;"/></root></mxGraphModel>'
    )

    urls = xml_icon_fixer.extract_iconify_urls(content)

    assert list(urls.keys()) == [
        "https://api.iconify.design/lucide:landmark.svg?color=%23000000"
    ]


def test_extract_iconify_urls_trims_html_escaped_quote_suffixes():
    content = (
        '<mxGraphModel><root><mxCell value="&lt;img src=&quot;https://api.iconify.design/'
        'lucide:globe.svg?color=%23000000&quot;/&gt;"/></root></mxGraphModel>'
    )

    urls = xml_icon_fixer.extract_iconify_urls(content)

    assert list(urls.keys()) == [
        "https://api.iconify.design/lucide:globe.svg?color=%23000000"
    ]


def test_extract_iconify_urls_trims_style_semicolon_suffix():
    content = (
        '<mxGraphModel><root><mxCell style="shape=image;image=https://api.iconify.design/'
        'mdi/home.svg;aspect=fixed;"/></root></mxGraphModel>'
    )

    urls = xml_icon_fixer.extract_iconify_urls(content)

    assert list(urls.keys()) == ["https://api.iconify.design/mdi/home.svg"]


def test_process_xml_content_replaces_icons_and_keeps_xml_valid():
    source = (
        '<mxGraphModel><root><mxCell style="shape=image;image=https://api.iconify.design/'
        'mdi/home.svg;aspect=fixed;"/></root></mxGraphModel>'
    )

    def fake_fetcher(url):
        assert url == "https://api.iconify.design/mdi/home.svg"
        return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M0 0h24v24H0z"/></svg>'

    updated, replacements = xml_icon_fixer.process_xml_content(source, fetcher=fake_fetcher)

    assert replacements == 1
    assert "data:image/svg+xml;utf8," in updated
    assert "https://api.iconify.design/mdi/home.svg" not in updated
    valid, error = xml_icon_fixer.validate_xml(updated)
    assert valid, error


def test_process_xml_content_rejects_invalid_input_xml():
    with pytest.raises(xml_icon_fixer.IconProcessingError, match="Input XML is invalid"):
        xml_icon_fixer.process_xml_content("<mxGraphModel>")


def test_process_xml_content_rejects_invalid_svg_from_fetcher():
    source = (
        '<mxGraphModel><root><mxCell style="image=https://api.iconify.design/'
        'mdi/home.svg;"/></root></mxGraphModel>'
    )

    def fake_fetcher(_url):
        return "<not-svg>"

    with pytest.raises(xml_icon_fixer.IconProcessingError, match="not valid SVG XML"):
        xml_icon_fixer.process_xml_content(source, fetcher=fake_fetcher)


def test_process_text_route_returns_replacement_count(client, monkeypatch):
    def fake_process(content, fetcher=xml_icon_fixer.fetch_svg):
        assert "mxGraphModel" in content
        return "<mxGraphModel />", 2

    monkeypatch.setattr(xml_icon_fixer, "process_xml_content", fake_process)

    response = client.post("/process-text", json={"xml": "<mxGraphModel></mxGraphModel>"})

    assert response.status_code == 200
    assert response.get_json() == {"content": "<mxGraphModel />", "replacements": 2}


def test_upload_route_reports_partial_success(client, monkeypatch):
    def fake_process(content, fetcher=xml_icon_fixer.fetch_svg):
        if "broken" in content:
            raise xml_icon_fixer.IconProcessingError("Broken XML payload")
        return content.replace("icon", "fixed"), 1

    monkeypatch.setattr(xml_icon_fixer, "process_xml_content", fake_process)

    response = client.post(
        "/upload",
        data={
            "files": [
                (io.BytesIO(b"<mxGraphModel>icon</mxGraphModel>"), "diagram.drawio"),
                (io.BytesIO(b"broken"), "broken.xml"),
                (io.BytesIO(b"plain text"), "notes.txt"),
            ]
        },
        content_type="multipart/form-data",
    )

    payload = response.get_json()

    assert response.status_code == 200
    assert len(payload["files"]) == 1
    assert payload["files"][0]["file"] == "diagram.drawio"
    assert payload["files"][0]["replacements"] == 1
    assert len(payload["errors"]) == 2


def test_upload_route_rejects_non_utf8(client):
    response = client.post(
        "/upload",
        data={"files": [(io.BytesIO(b"\xff\xfe\x00"), "diagram.xml")]},
        content_type="multipart/form-data",
    )

    assert response.status_code == 400
    assert response.get_json()["errors"][0]["error"] == "File must be UTF-8 encoded text."


def test_download_route_rejects_missing_file(client):
    response = client.get("/download/missing.xml")

    assert response.status_code == 404
    assert response.get_json()["error"] == "File not found."
