#
# Copyright (C) 2020
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.
#

import os
import os.path as op
import sqlite3
from datetime import date, datetime, timedelta

import io
import zipfile

from flask import (
    Flask,
    abort,
    current_app,
    g,
    render_template,
    request,
    send_file,
    jsonify,
)

from .forfeit_games import get_player_forfeit_games
from .bracket import DEFAULT_BRACKET, build_bracket
from .playoffs import get_playoff2, get_playoff4, PlayoffOutcome
from .announcements import get_announcements
from .standings import compute_standings
from .strikes import get_player_strikes, get_strike_stats


def _db_get():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"], detect_types=sqlite3.PARSE_DECLTYPES)
        g.db.row_factory = sqlite3.Row
    return g.db


def _db_close(e=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def _ordered_alphanumerically(x: str, y: str) -> bool:
    # returns True if x is the alphanumerically higher-ranked string,
    # i.e. "abcde" before "efgh"
    return x.lower() < y.lower()


def create_app():
    app = Flask(__name__)
    db_path = op.join(app.instance_path, os.getenv("RAGLWEB_DATABASE", "db-ragl.sqlite3"))
    print("Database path: " + db_path)
    app.config.from_mapping(
        DATABASE=db_path,
        STRIKE_LIMIT=3,
    )
    cfg_file = os.environ.get("RAGL_CONFIG", app.instance_path + "/ragl_config.py")
    app.config.from_pyfile(cfg_file)
    app.config.from_prefixed_env()
    app.teardown_appcontext(_db_close)
    return app


app = create_app()

cfg = app.config


def _get_standings(db):
    players = db.execute("""
        SELECT
            profile_id,
            profile_name,
            avatar_url,
            wins,
            losses,
            division,
            status
        FROM players
        """).fetchall()
    outcomes = db.execute("SELECT profile_id0, profile_id1 FROM outcomes").fetchall()
    forfeit_games = db.execute("SELECT profile_id0, profile_id1 FROM forfeit_games").fetchall()
    strike_counts = get_strike_stats(db)

    return compute_standings(
        players,
        outcomes,
        forfeit_games,
        strike_counts,
        app.config["GAMES_PER_MATCH"],
        app.config.get("STRIKE_LIMIT", 3),
    )


@app.route("/")
def scoreboards():
    db = _db_get()

    scoreboards = _get_standings(db)

    for rows in scoreboards.values():
        for row in rows:
            if row["disqualified"]:
                row["status"] = f"⛔ Disqualified ({row['strikes']} strikes)"
            elif row["status"] == "SF":
                row["status"] = "⛔ Season Forfeit"
            elif row["played"] == row["max_matches"]:
                row["status"] = "✅ All matchups completed"
            else:
                row["status"] = ""  # TODO: handle late status

    return render_template(
        "scoreboards.html",
        cfg=cfg,
        scoreboards=scoreboards,
        announcements=get_announcements(
            app.instance_path + "/" + app.config.get("ANNOUNCEMENTS_YAML_FILE", "announcements.yml")
        ),
    )


def _get_games(db, outcomes_table, order="DESC"):
    cur = db.execute(f"""
        SELECT
            hash,
            end_time,
            profile_id0,
            profile_id1,
            p0.profile_name as p0_name,
            p1.profile_name as p1_name,
            p0.division as p0_division,
            p1.division as p1_division,
            map_title
        FROM {outcomes_table} o
        LEFT JOIN players p0 ON p0.profile_id = o.profile_id0
        LEFT JOIN players p1 ON p1.profile_id = o.profile_id1
        ORDER BY o.end_time {order}""")
    matches = cur.fetchall()
    cur.close()

    games = []
    for match in matches:
        game = dict(
            hash=match["hash"],
            date=match["end_time"],
            map=match["map_title"],
            p0=match["p0_name"],
            p1=match["p1_name"],
            p0_id=match["profile_id0"],
            p1_id=match["profile_id1"],
            p0_division=match["p0_division"],
            p1_division=match["p1_division"],
        )
        games.append(game)

    return games


def _get_playoff_seeds(db):
    """Map bracket slot names to players using completed division standings."""
    seeds = {}
    standings = _get_standings(db)
    completed = {}
    for division, rows in standings.items():
        eligible = [row for row in rows if row["eligible"]]
        completed[division] = bool(eligible) and all(row["played"] >= row["max_matches"] for row in eligible)
        if not completed[division]:
            continue
        for row in eligible:
            seeds[f"{division} {row['row_id']}"] = (row["profile_id"], row["name"])

    cur = db.execute("""
        SELECT po.label, pp.profile_id, p.profile_name, p.division
        FROM playoff_playersets pp
        JOIN playoffs po ON po.label = pp.playoff_id
        LEFT JOIN players p ON p.profile_id = pp.profile_id
        WHERE LOWER(po.label) LIKE '%tiebreaker%'
        ORDER BY pp.rowid
        """)
    tiebreakers = {}
    for row in cur:
        tiebreakers.setdefault(row["label"], []).append(row)
    cur.close()

    chosen = next(
        (players for label, players in tiebreakers.items() if "masters" in label.lower()),
        None,
    )
    if chosen is None and tiebreakers:
        chosen = next(iter(tiebreakers.values()))
    if chosen and all(completed.get(row["division"], False) for row in chosen):
        for index, row in enumerate(chosen[:2]):
            seeds[f"TB{index + 1}"] = (row["profile_id"], row["profile_name"])

    return seeds


def _compute_playoffs(db):
    games = _get_games(db, "playoff_outcomes", order="ASC")

    outcomes = [PlayoffOutcome((g["p0_id"], g["p0"]), (g["p1_id"], g["p1"]), g["hash"]) for g in games]
    bracket_outcomes = list(outcomes)

    cur = db.execute("SELECT label, bestof FROM playoffs")
    playoffs = cur.fetchall()
    cur.close()

    playoffs_data = []
    for playoff in playoffs:
        cur = db.execute(
            """
            SELECT
                pp.profile_id as id,
                p.profile_name as name
            FROM playoff_playersets pp
            LEFT JOIN players p ON p.profile_id = pp.profile_id
            WHERE pp.playoff_id=:label
        """,
            dict(label=playoff["label"]),
        )
        players = [(r["id"], r["name"]) for r in cur]
        cur.close()

        if len(players) == 4:
            matchups = get_playoff4(playoff["bestof"], players, outcomes)
        elif len(players) == 2:
            matchups = get_playoff2(playoff["bestof"], players, outcomes, label=playoff["label"])
        else:
            continue

        playoffs_data.append(
            dict(
                label=playoff["label"],
                bestof=playoff["bestof"],
                matchups=matchups,
            )
        )

    game_info = {o.replay_hash: (o.category, o.match_title) for o in bracket_outcomes if o.replay_hash and o.category}
    for game in games:
        info = game_info.get(game["hash"])
        game["stage"] = info[0] if info else ""
        game["match_title"] = info[1] if info else ""

    return games, playoffs, playoffs_data, bracket_outcomes


@app.route("/playoffs")
def playoffs():
    db = _db_get()
    games, playoffs_rows, playoffs_data, bracket_outcomes = _compute_playoffs(db)

    bracket = None
    if app.config.get("SHOW_PLAYOFF_BRACKET", True) and (playoffs_rows or games):
        bracket_spec = app.config.get("PLAYOFF_BRACKET", DEFAULT_BRACKET)
        bracket = build_bracket(bracket_outcomes, _get_playoff_seeds(db), bracket_spec)

    return render_template(
        "playoffs.html",
        cfg=cfg,
        games=games,
        playoffs=playoffs_data,
        bracket=bracket,
    )


@app.route("/games")
def games():
    db = _db_get()
    games = _get_games(db, "outcomes")

    selected_division = request.args.get("division", "").strip()
    player_query = request.args.get("player", "").strip()

    if selected_division:
        games = [game for game in games if game["p0_division"] == selected_division]

    if player_query:
        needle = player_query.casefold()
        games = [
            game for game in games if needle in (game["p0"] or "").casefold() or needle in (game["p1"] or "").casefold()
        ]

    # create an unspoiled list of games (players ordered alphanumerically, additional "winner" attribute)
    for game in games:
        p0, p0_id, p1, p1_id = game["p0"], game["p0_id"], game["p1"], game["p1_id"]
        # re-order players alphanumerically if necessary
        if p0 and p1 and not _ordered_alphanumerically(p0, p1):
            game.update(p0=p1, p0_id=p1_id, p1=p0, p1_id=p0_id)
        game["winner"] = p0

    divisions = [row["division"] for row in db.execute("SELECT DISTINCT division FROM players ORDER BY division")]

    return render_template(
        "games.html",
        cfg=cfg,
        games=games,
        divisions=divisions,
        selected_division=selected_division,
        player_query=player_query,
    )


@app.route("/games/json")
def games_json():
    db = _db_get()
    games = _get_games(db, "playoff_outcomes")
    games += _get_games(db, "outcomes")
    return jsonify(games)


def _get_player_info(db, profile_id):
    cur = db.execute(
        """
        SELECT
            profile_name,
            avatar_url,
            division,
            status
        FROM players
        WHERE profile_id = :pid
        LIMIT 1""",
        dict(pid=profile_id),
    )
    row = cur.fetchone()
    cur.close()
    if row is None:
        abort(404)
    player_info = dict(
        profile_name=row["profile_name"],
        avatar_url=row["avatar_url"],
        division=row["division"],
        status=row["status"],
    )
    return player_info


def _get_player_records(db, profile_id):
    cur = db.execute(
        """
        SELECT
            hash,
            end_time,
            profile_id0,
            profile_id1,
            p0.profile_name as p0_name,
            p1.profile_name as p1_name,
            map_title
        FROM outcomes o
        LEFT JOIN players p0 ON p0.profile_id = o.profile_id0
        LEFT JOIN players p1 ON p1.profile_id = o.profile_id1
        WHERE :pid in (o.profile_id0, o.profile_id1)
        ORDER BY o.end_time ASC""",
        dict(pid=profile_id),
    )
    records = {}
    for match in cur:
        if match["profile_id0"] == profile_id:
            opponent = match["p1_name"]
            opponent_id = match["profile_id1"]
            outcome = "Won"
        elif match["profile_id1"] == profile_id:
            opponent = match["p0_name"]
            opponent_id = match["profile_id0"]
            outcome = "Lost"
        else:
            assert False

        game = dict(
            opponent=opponent,
            opponent_id=opponent_id,
            date=datetime.fromisoformat(match["end_time"]).strftime("%Y-%m-%d"),
            map=match["map_title"],
            outcome=outcome,
            hash=match["hash"],
        )

        games = records.get(opponent_id, [])
        games.append(game)
        records[opponent_id] = games[:2]  # XXX: cap to 2 for now

    cur.close()

    return records


def _get_player_opponents(db, profile_id, division):
    cur = db.execute(
        """
        SELECT
            profile_id,
            profile_name,
            status
        FROM players
        WHERE
            profile_id != :pid AND
            division = :division
        ORDER BY profile_name COLLATE NOCASE
        """,
        dict(pid=profile_id, division=division),
    )

    for row in cur:
        yield dict(
            opponent_id=row["profile_id"],
            opponent=row["profile_name"],
            status=row["status"],
        )

    cur.close()


@app.route("/player/<int:profile_id>")
def player(profile_id):
    db = _db_get()

    player_info = _get_player_info(db, profile_id)
    records = _get_player_records(db, profile_id)
    records = records | get_player_forfeit_games(db, profile_id)
    opponents = _get_player_opponents(db, profile_id, player_info["division"])
    strikes = get_player_strikes(db, profile_id)

    cfg = app.config
    strike_limit = cfg.get("STRIKE_LIMIT", 3)
    strike_count = len(strikes)

    # Complete opponent information with potential records
    matches = []
    matchup_count, matchup_done_count = 0, 0
    for opponent in opponents:
        games = records.get(opponent["opponent_id"], [])
        matchup_done = len(games) == cfg["GAMES_PER_MATCH"]
        opponent["games"] = games
        if "SF" in (player_info["status"], opponent["status"]):
            opponent["status"] = "⛔ Canceled"
        else:
            opponent["status"] = "✅ All matches played" if matchup_done else "🕒 Pending"
            matchup_done_count += matchup_done
            matchup_count += 1
        matches.append(opponent)

    group_stage_end_time = cfg["START_TIME"] + timedelta(weeks=cfg["GROUP_STAGE_WEEKS"])
    # Calculate the fraction of the group stage that's complete.
    group_stage_completion = min(
        1, max(0, (date.today() - cfg["START_TIME"]) / (group_stage_end_time - cfg["START_TIME"]))
    )

    matchup_expected_done = int(matchup_count * group_stage_completion)

    if strike_count >= strike_limit:
        status = f"⛔ Disqualified ({strike_count} strikes)"
    elif player_info["status"] == "SF":
        status = "⛔ Season Forfeit"
    elif matchup_count == matchup_done_count:
        status = "✅ All matchups completed"
    elif matchup_expected_done > matchup_done_count:
        status = (
            f"⚠️ Late by {matchup_expected_done-matchup_done_count} matchup(s): "
            f"{matchup_expected_done}/{matchup_count} matchup(s) expected done by now"
        )
    else:
        status = "🟢 In time"

    player = dict(
        profile_name=player_info["profile_name"],
        avatar_url=player_info["avatar_url"],
        status=status,
        strikes=strikes,
        strike_count=strike_count,
        strike_limit=strike_limit,
        matchup_done_count=matchup_done_count,
        matchup_count=matchup_count,
        start_time=app.config["START_TIME"],
        end_time=group_stage_end_time,
    )

    return render_template("player.html", player=player, matches=matches, cfg=cfg)


@app.route("/info")
def info():
    map_pack_version = app.config["MAP_PACK_VERSION"]
    league_title_abbreviation = app.config["LEAGUE_TITLE_SHORT"].lower()
    return render_template(
        "info.html",
        map_pack_file=f"{league_title_abbreviation}-map-pack-{map_pack_version}.zip",
        cfg=app.config,
    )


def _make_division_prefix(division_title):
    """Convert human readable division title into prefix to use in filename."""
    words = division_title.upper().split()
    division_prefix = words[0]
    if division_prefix.endswith("S"):
        division_prefix = division_prefix[:-1]
    division_prefix += "".join(word[0] for word in words[1:])
    season = app.config["SEASON"]
    league = app.config["LEAGUE_TITLE_SHORT"]
    prefix = f"{league}-S{season:02d}-{division_prefix}-"
    return prefix


def _get_replay_row(db, replay_hash, outcomes_table):
    cur = db.execute(
        f"""
        SELECT
            filename,
            p0.division as p0_division,
            p1.division as p1_division
        FROM {outcomes_table} o
        LEFT JOIN players p0 ON p0.profile_id = o.profile_id0
        LEFT JOIN players p1 ON p1.profile_id = o.profile_id1
        WHERE hash=:hash
        """,
        dict(hash=replay_hash),
    )
    row = cur.fetchone()
    cur.close()
    return row


def _playoff_prefix():
    season = app.config["SEASON"]
    league = app.config["LEAGUE_TITLE_SHORT"]
    return f"{league}-S{season:02d}-PLAYOFF-"


def _send_replay(row, prefix):
    if row is None:
        abort(404)
    fullpath = row["filename"]
    if not op.isfile(fullpath):
        abort(404)
    attachment_filename = prefix + op.basename(fullpath)
    return send_file(fullpath, as_attachment=True, download_name=attachment_filename)


@app.route("/replay/<replay_hash>")
def replay(replay_hash):
    db = _db_get()
    row = _get_replay_row(db, replay_hash, "outcomes")
    if row is not None:
        p0_division = row["p0_division"]
        p1_division = row["p1_division"]
        if p0_division is None or p1_division is None or p0_division != p1_division:
            abort(404)
        prefix = _make_division_prefix(p0_division)
    else:
        # Older/stale links may point at a playoff replay through the regular
        # replay route. Serve it when the hash exists there.
        row = _get_replay_row(db, replay_hash, "playoff_outcomes")
        prefix = _playoff_prefix()
    return _send_replay(row, prefix)


@app.route("/replay_playoff/<replay_hash>")
def replay_playoff(replay_hash):
    db = _db_get()
    row = _get_replay_row(db, replay_hash, "playoff_outcomes")
    return _send_replay(row, _playoff_prefix())


def _slugify(value):
    cleaned = "".join(ch if ch.isalnum() else "-" for ch in value.lower())
    parts = [part for part in cleaned.split("-") if part]
    return "-".join(parts) or "match"


@app.route("/playoff_replays/<playoff_label>/<int:p0_id>/<int:p1_id>.zip")
def playoff_replays(playoff_label, p0_id, p1_id):
    db = _db_get()
    _, _, playoffs_data, _ = _compute_playoffs(db)

    selected = None
    for playoff in playoffs_data:
        if playoff["label"] != playoff_label:
            continue
        for matchup in playoff["matchups"]:
            category, _markers, (p0, p1), _scores, replay_hashes = matchup
            ids = {p0[0], p1[0]}
            if ids == {p0_id, p1_id}:
                selected = (playoff, category, p0, p1, replay_hashes)
                break
        if selected:
            break

    if selected is None:
        abort(404)

    playoff, category, p0, p1, replay_hashes = selected
    replay_hashes = [h for h in replay_hashes if h]
    if not replay_hashes:
        abort(404)

    rows = []
    for replay_hash in replay_hashes:
        row = _get_replay_row(db, replay_hash, "playoff_outcomes")
        if row is None or not op.isfile(row["filename"]):
            abort(404)
        rows.append(row)

    bestof = int(playoff["bestof"])
    padded = list(rows)
    while len(padded) < bestof:
        padded.append(rows[-1])

    prefix = _playoff_prefix()
    stage = category if category and category != playoff_label else playoff_label
    match_slug = _slugify(f"{stage}-{p0[1]}-vs-{p1[1]}")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for index, row in enumerate(padded, start=1):
            ext = op.splitext(row["filename"])[1] or ".orarep"
            arcname = f"{prefix}{match_slug}-game{index}{ext}"
            zf.write(row["filename"], arcname=arcname)
    buf.seek(0)

    return send_file(
        buf,
        as_attachment=True,
        download_name=f"{prefix}{match_slug}.zip",
        mimetype="application/zip",
    )
