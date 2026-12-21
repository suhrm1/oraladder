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

    matchups = get_playoff2(3, [p0, p1], records, label="Masters Tiebreaker")

    assert matchups[0][0] == "Masters Tiebreaker"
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
    matchup_row = next(
        row for row in re.findall(r"<tr>(.*?)</tr>", body, re.S) if "playoff_replays/Masters/1/2.zip" in row
    )
    assert "Alpha" in matchup_row
    assert "Beta" in matchup_row
    assert "playoff_replays/Masters/1/2.zip" in matchup_row


def test_playoff_game_records_show_spoiler_match_title(tmp_path):
    response = _make_client(tmp_path).get("/playoffs")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "<th>Match</th>" in body
    # stage + matchup are hidden behind spoiler class in a single column
    assert '<td class="spoiler">Masters: Alpha vs Beta</td>' in body


def test_playoff_replays_zip_pads_short_set_with_final_game(tmp_path):
    # Rebuild DB with real replay files and a BO3 decided in 2 games.
    db_path = tmp_path / "db2.sqlite3"
    replay_dir = tmp_path / "replays"
    replay_dir.mkdir()
    (replay_dir / "g1.orarep").write_text("replay-1")
    (replay_dir / "g2.orarep").write_text("replay-2")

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
    db.executemany("INSERT INTO playoff_playersets VALUES (?, ?)", [("Masters", 1), ("Masters", 2)])
    db.executemany(
        "INSERT INTO playoff_outcomes VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                "h1",
                "2026-11-01 20:00:00",
                "2026-11-01 20:30:00",
                str(replay_dir / "g1.orarep"),
                1,
                2,
                "gdi",
                "nod",
                "gdi",
                "nod",
                "map-uid",
                "Map 1",
            ),
            (
                "h2",
                "2026-11-01 20:30:00",
                "2026-11-01 21:00:00",
                str(replay_dir / "g2.orarep"),
                1,
                2,
                "gdi",
                "nod",
                "gdi",
                "nod",
                "map-uid",
                "Map 2",
            ),
        ],
    )
    db.commit()
    db.close()

    app.config.update(TESTING=True, DATABASE=str(db_path))
    response = app.test_client().get("/playoff_replays/Masters/1/2.zip")

    assert response.status_code == 200
    assert response.mimetype == "application/zip"

    import io, zipfile

    zf = zipfile.ZipFile(io.BytesIO(response.data))
    names = zf.namelist()
    assert len(names) == 3
    assert names[0].endswith("-game1.orarep")
    assert names[1].endswith("-game2.orarep")
    assert names[2].endswith("-game3.orarep")
    assert zf.read(names[0]) == b"replay-1"
    assert zf.read(names[1]) == b"replay-2"
    # padded with final game copy for spoiler-free full set
    assert zf.read(names[2]) == b"replay-2"
    # names should not leak outcome; they contain matchup identity but not winner
    assert "alpha" in names[0].lower()
    assert "beta" in names[0].lower()
    assert "won" not in names[0].lower()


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
        + series(3, 6, 4, 1)
        + series(2, 8, 4, 0)
        + series(1, 7, 4, 2)
        + series(4, 9, 4, 0)
        + series(3, 2, 4, 1)
        + series(1, 4, 4, 1)
        + series(2, 4, 1, 4)
        + series(3, 1, 4, 3)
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
    assert (by_id["F"]["score0"], by_id["F"]["score1"]) == (4, 3)
    assert len(by_id["F"]["replays"]) == 7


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
    assert "Masters playoffs (BO3)" in body  # existing playoff details remain visible
    assert "playoff_replays/Masters/1/2.zip" in body


def test_bracket_resolves_outcomes_with_player_name_tuples():
    # Route stores outcomes as ((id, name), (id, name)); bracket must still match by ID.
    seeds = {"TB1": (1, "Orb"), "TB2": (2, "Tux")}
    T = PlayoffOutcome
    records = [
        T((1, "Orb"), (2, "Tux"), "h1"),
        T((2, "Tux"), (1, "Orb"), "h2"),
        T((1, "Orb"), (2, "Tux"), "h3"),
    ]

    bracket = build_bracket(records, seeds)
    by_id = {match["id"]: match for match in bracket["matches"]}

    assert by_id["TB"]["winner_index"] == 0
    assert (by_id["TB"]["score0"], by_id["TB"]["score1"]) == (2, 1)
    assert by_id["TB"]["replays"] == ["h1", "h2", "h3"]
