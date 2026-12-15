import re
import sqlite3
from pathlib import Path

from raglweb import app
from raglweb.playoffs import PlayoffOutcome, get_playoff2

SCHEMA_PATH = Path(__file__).parent.parent / "laddertools" / "ragl.sql"


def test_get_playoff2_returns_replay_hash_per_game():
    p0, p1 = (1, "Alpha"), (2, "Beta")
    records = [
        PlayoffOutcome(p0, p1, "hash-1"),
        PlayoffOutcome(p1, p0, "hash-2"),
        PlayoffOutcome(p0, p1, "hash-3"),
    ]

    matchups = get_playoff2(3, [p0, p1], records)

    assert matchups[0][-1] == ["hash-1", "hash-2", "hash-3"]


def _make_client(tmp_path):
    db_path = tmp_path / "db.sqlite3"
    db = sqlite3.connect(db_path)
    db.executescript(SCHEMA_PATH.read_text())
    db.executemany(
        "INSERT INTO players VALUES (?,?,?,?,?,?,?)",
        [
            (1, "Alpha", "", 1, 0, "Masters", None),
            (2, "Beta", "", 0, 1, "Masters", None),
        ],
    )
    db.execute("INSERT INTO playoffs VALUES ('Masters', 3)")
    db.executemany(
        "INSERT INTO playoff_playersets VALUES (?, ?)",
        [("Masters", 1), ("Masters", 2)],
    )
    db.executemany(
        "INSERT INTO playoff_outcomes VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                "hash-1",
                "2026-11-01 20:00:00",
                "2026-11-01 20:30:00",
                str(tmp_path / "hash-1.orarep"),
                1,
                2,
                "gdi",
                "nod",
                "gdi",
                "nod",
                "map-uid",
                "Map Title",
            ),
            (
                "hash-2",
                "2026-11-01 20:30:00",
                "2026-11-01 21:00:00",
                str(tmp_path / "hash-2.orarep"),
                2,
                1,
                "nod",
                "gdi",
                "nod",
                "gdi",
                "map-uid",
                "Map Title",
            ),
            (
                "hash-3",
                "2026-11-01 21:00:00",
                "2026-11-01 21:30:00",
                str(tmp_path / "hash-3.orarep"),
                1,
                2,
                "gdi",
                "nod",
                "gdi",
                "nod",
                "map-uid",
                "Map Title",
            ),
        ],
    )
    db.commit()
    db.close()

    app.config.update(TESTING=True, DATABASE=str(db_path))
    return app.test_client()


def test_playoff_matchup_row_links_each_game_replay(tmp_path):
    response = _make_client(tmp_path).get("/playoffs")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    matchup_row = next(row for row in re.findall(r"<tr>(.*?)</tr>", body, re.S) if "TieBreaker" in row)
    assert matchup_row.count('href="/replay_playoff/hash-') == 3
    assert 'title="Download game 1"' in matchup_row
    assert 'title="Download game 3"' in matchup_row
