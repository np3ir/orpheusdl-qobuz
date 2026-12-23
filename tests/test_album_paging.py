"""Offline tests: artists and labels with more than one page of albums.

The module imports OrpheusDL's `utils`, so run with OrpheusDL on the path:
    PYTHONPATH=<OrpheusDL folder> python -m pytest tests
"""
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    'qobuz_under_test', ROOT / '__init__.py', submodule_search_locations=[str(ROOT)])
sys.modules['qobuz_under_test'] = importlib.util.module_from_spec(spec)
from qobuz_under_test.interface import ModuleInterface
from qobuz_under_test.qobuz_api import Qobuz

SERVER_PAGE_MAX = 500


def album(n):
    return {'id': f'a{n}', 'title': f'Album {n}', 'tracks_count': 1, 'duration': 60}


class FakeQobuzServer:
    """Answers artist/get and label/get like Qobuz: never more than 500 albums."""

    def __init__(self, albums, total=None, fail_at=None):
        self.albums = albums
        self.total = len(albums) if total is None else total
        self.fail_at = fail_at
        self.offsets = []
        self.headers = {}

    def get(self, url, params, timeout):
        offset, limit = int(params['offset']), int(params['limit'])
        self.offsets.append(offset)
        if offset == self.fail_at:
            return SimpleNamespace(status_code=500, text='server error')
        items = self.albums[offset:offset + min(limit, SERVER_PAGE_MAX)]
        body = {'id': 7, 'name': 'Big One', 'albums': {'total': self.total, 'items': items}}
        return SimpleNamespace(status_code=200, json=lambda: body)


def session_for(server):
    session = Qobuz('1', 'secret', RuntimeError)
    session.s = server
    return session


def ids(page):
    return [a['id'] for a in page['albums']['items']]


both = pytest.mark.parametrize('method', ['get_artist', 'get_label'])


@both
def test_all_pages_are_fetched_in_order(method, capsys):
    server = FakeQobuzServer([album(n) for n in range(1201)])
    page = getattr(session_for(server), method)('7')
    assert ids(page) == [f'a{n}' for n in range(1201)]
    assert page['name'] == 'Big One'
    assert server.offsets == [0, 500, 1000]
    assert capsys.readouterr().out == ''


@both
def test_single_page_needs_one_request(method, capsys):
    server = FakeQobuzServer([album(n) for n in range(3)])
    assert len(ids(getattr(session_for(server), method)('7'))) == 3
    assert server.offsets == [0]
    assert capsys.readouterr().out == ''


@both
def test_empty_page_before_total_stops_and_warns(method, capsys):
    server = FakeQobuzServer([album(n) for n in range(700)], total=1201)
    assert len(ids(getattr(session_for(server), method)('7'))) == 700
    assert server.offsets == [0, 500, 700]
    out = capsys.readouterr().out
    assert 'WARNING' in out and 'Big One' in out and '700' in out and '1201' in out


@both
def test_repeated_ids_are_kept_once_and_warned(method, capsys):
    # The second page starts by repeating the last 10 albums of the first one.
    albums = [album(n) for n in range(500)] + [album(n) for n in range(490, 600)]
    server = FakeQobuzServer(albums)
    assert ids(getattr(session_for(server), method)('7')) == [f'a{n}' for n in range(600)]
    out = capsys.readouterr().out
    assert 'WARNING' in out and '600' in out and '610' in out


@both
def test_failed_later_page_is_an_error_not_a_short_list(method):
    server = FakeQobuzServer([album(n) for n in range(1201)], fail_at=500)
    with pytest.raises(RuntimeError, match='server error'):
        getattr(session_for(server), method)('7')


@pytest.mark.parametrize('info_method, args', [('get_artist_info', (False,)), ('get_label_info', ())])
def test_info_lists_every_album(info_method, args):
    interface = ModuleInterface.__new__(ModuleInterface)
    interface.session = session_for(FakeQobuzServer([album(n) for n in range(1201)]))
    interface._ensure_credentials = lambda *a, **k: None
    info = getattr(interface, info_method)('7', *args)
    assert [a['id'] for a in info.albums] == [f'a{n}' for n in range(1201)]
