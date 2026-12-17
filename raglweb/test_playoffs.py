import re
import sqlite3
from itertools import count
from pathlib import Path

from raglweb import app
from raglweb.bracket import build_bracket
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


def test_bracket_resolves_winners_and_losers_into_later_rounds():
    seeds = {
        "TB1": (1, "Orb"),
        "TB2": (2, "Tux"),
        "Masters 1": (3, "Alpha"),
        "Masters 2": (4, "Beta"),
        "Masters 5": (8, "Epsilon"),
        "Recruits 1": (6, "Recruit"),
        "Minions 1": (7, "Minion One"),
        "Minions 2": (9, "Minion Two"),
    }
    T = PlayoffOutcome
    hashes = count(1)

    def series(p0, p1, p0_wins, p1_wins):
        winners = []
        for game in range(max(p0_wins, p1_wins)):
            if game < p0_wins:
                winners.append(p0)
            if game < p1_wins:
                winners.append(p1)
        return [T(winner, p1 if winner == p0 else p0, f"hash-{next(hashes)}") for winner in winners]

    records = (
        series(1, 2, 2, 0)
        + series(3, 6, 3, 1)
        + series(2, 8, 3, 0)
        + series(1, 7, 3, 2)
        + series(4, 9, 3, 0)
        + series(3, 2, 3, 1)
        + series(1, 4, 3, 1)
        + series(2, 4, 1, 3)
        + series(3, 1, 3, 2)
    )

    bracket = build_bracket(records, seeds)
    by_id = {match["id"]: match for match in bracket["matches"]}

    assert by_id["TB"]["winner_index"] == 0
    assert by_id["TB"]["feeds"] == [
        {"row": "QF3:0", "kind": "winner", "from": "TB"},
        {"row": "QF2:0", "kind": "loser", "from": "TB"},
    ]
    assert by_id["QF3"]["player0"] == {"id": 1, "name": "Orb"}
    assert by_id["QF3"]["slot0_display"] == "Winner TB"
    assert by_id["QF2"]["player0"] == {"id": 2, "name": "Tux"}
    assert by_id["QF2"]["slot0_display"] == "Loser TB"

    assert by_id["SF1"]["player0"]["name"] == "Alpha"
    assert by_id["SF1"]["player1"]["name"] == "Tux"
    assert by_id["SF2"]["player0"]["name"] == "Orb"
    assert by_id["SF2"]["player1"]["name"] == "Beta"

    assert by_id["BR"]["player0"]["name"] == "Tux"
    assert by_id["BR"]["player1"]["name"] == "Beta"
    assert by_id["BR"]["winner_index"] == 1

    assert by_id["F"]["player0"]["name"] == "Alpha"
    assert by_id["F"]["player1"]["name"] == "Orb"
    assert by_id["F"]["winner_index"] == 0
    assert (by_id["F"]["score0"], by_id["F"]["score1"]) == (3, 2)
    assert len(by_id["F"]["replays"]) == 5


def test_playoffs_page_renders_interactive_bracket(tmp_path):
    response = _make_client(tmp_path).get("/playoffs")
    body = response.get_data(as_text=True)

    assert '<svg class="bracket"' in body
    assert 'data-match="TB"' in body
    assert 'data-match="QF3"' in body
    assert "data-feeds=" in body
    assert "bracket.js" in body


def test_playoff_qualifiers_are_hidden_until_division_is_complete(tmp_path):
    client = _make_client(tmp_path)

    body = client.get("/playoffs").get_data(as_text=True)
    assert 'data-player0-name="Alpha"' not in body

    db = sqlite3.connect(app.config["DATABASE"])
    db.execute("UPDATE players SET wins = 2 WHERE profile_id = 1")
    db.execute("UPDATE players SET losses = 2 WHERE profile_id = 2")
    db.execute(
        "INSERT INTO outcomes VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "regular-1",
            "2026-11-02 20:00:00",
            "2026-11-02 20:30:00",
            str(tmp_path / "regular-1.orarep"),
            1,
            2,
            "gdi",
            "nod",
            "gdi",
            "nod",
            "map-uid",
            "Map Title",
        ),
    )
    db.commit()
    db.close()

    body = client.get("/playoffs").get_data(as_text=True)
    assert 'data-player0-name="Alpha"' in body


def test_bracket_can_be_suppressed_by_config(tmp_path):
    original = app.config.get("SHOW_PLAYOFF_BRACKET", True)
    app.config["SHOW_PLAYOFF_BRACKET"] = False
    try:
        body = _make_client(tmp_path).get("/playoffs").get_data(as_text=True)
    finally:
        app.config["SHOW_PLAYOFF_BRACKET"] = original

    assert '<svg class="bracket"' not in body
    assert "TieBreaker" in body  # existing playoff details remain visible
