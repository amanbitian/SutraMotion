import base64
import io
import zipfile

import pytest

from sutramotion.services.presenter_document import extract


def encoded(data):
    return base64.b64encode(data).decode("ascii")


def test_extract_text_and_word_document():
    assert extract("notes.txt", encoded("Hello, world".encode())) == "Hello, world"
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Hello</w:t></w:r></w:p><w:p><w:r><w:t>World</w:t></w:r></w:p></w:body></w:document>')
    assert extract("notes.docx", encoded(stream.getvalue())) == "Hello\n\nWorld"


def test_rejects_unreadable_and_empty_documents():
    with pytest.raises(ValueError, match="valid base64"):
        extract("notes.txt", "not base64!")
    with pytest.raises(ValueError, match="No selectable text"):
        extract("notes.txt", encoded(b"  "))
    with pytest.raises(ValueError, match="PDF, DOCX"):
        extract("notes.exe", encoded(b"data"))
