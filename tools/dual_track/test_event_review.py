import json
from unittest.mock import MagicMock  # noqa: TID251

import pytest

from .event_review import ENDPOINT, review


def test_no_permission_no_file_or_network(tmp_path):
  with pytest.raises(PermissionError):
    review(tmp_path / 'missing.jpg', post=pytest.fail)
  jpeg = tmp_path / 'has-exif.jpg'
  jpeg.write_bytes(b'\xff\xd8\xffExif\0\0\xff\xd9')
  with pytest.raises(ValueError):
    review(jpeg, consent=True, post=pytest.fail)


@pytest.mark.parametrize('text,expected', [('roadworks', 'roadworks'), ('launch vehicle', 'unknown'), ('{"write":"Gap"}', 'unknown')])
def test_only_allowlisted_event_labels_return(tmp_path, monkeypatch, text, expected):
  monkeypatch.setenv('OPENAI_API_KEY', 'fake')
  pcm = tmp_path / 'private.pcm'
  pcm.write_bytes(bytes(3200))
  def post(url, **options):
    assert url == ENDPOINT and options['allow_redirects'] is False
    body = options['json']
    assert body['store'] is False and 'tools' not in body and 'private' not in str(body)
    response = MagicMock(status_code=200)
    item = {'type': 'message', 'content': [{'type': 'output_text', 'text': text}]}
    response.iter_content.return_value = [json.dumps({'status': 'completed', 'output': [item]}).encode()]
    return response
  assert review(pcm=pcm, consent=True, post=post) == expected
