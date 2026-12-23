from __future__ import annotations

import pytest
import requests

from trailhead import config
from trailhead.services import elevation_api
from trailhead.services.overpass import ServiceUnavailable


class Reply:
    def __init__(self, payload, status=200):
        self.payload = payload
        self.status = status

    def raise_for_status(self):
        if self.status >= 400:
            raise requests.HTTPError(str(self.status))

    def json(self):
        return self.payload


def test_batches_of_one_hundred(monkeypatch):
    sizes = []

    def get(url, params, headers, timeout):
        assert headers["User-Agent"] == config.USER_AGENT and timeout > 0
        count = len(params["latitude"].split(","))
        sizes.append(count)
        return Reply({"elevation": [1.0] * count})

    monkeypatch.setattr(requests, "get", get)
    assert elevation_api.fetch_elevations([(46.0, 11.0)] * 250) == [1.0] * 250
    assert sizes == [100, 100, 50]


@pytest.mark.parametrize(
    "reply",
    [
        Reply({}, 429),
        Reply({}),
        Reply({"elevation": [1.0]}),
        Reply({"elevation": [1.0, None]}),
        Reply({"elevation": [1.0, float("nan")]}),
    ],
)
def test_bad_reply_raises_instead_of_filling_zeros(monkeypatch, reply):
    monkeypatch.setattr(requests, "get", lambda *a, **k: reply)
    with pytest.raises(ServiceUnavailable):
        elevation_api.fetch_elevations([(46.0, 11.0), (46.1, 11.0)])


def test_no_coordinates_no_request():
    assert elevation_api.fetch_elevations([]) == []
