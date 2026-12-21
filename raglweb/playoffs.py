class PlayoffOutcome:
    def __init__(self, p0, p1, replay_hash=None):
        self.profile_pair = (p0, p1)
        self.replay_hash = replay_hash
        self.category = None
        self.match_title = None


def _pid(value):
    """Normalize a player or profile-pair element to a profile ID."""
    if isinstance(value, (tuple, list)):
        return value[0]
    return value


def _extract_records(records, p0, p1, n):
    win_score = n // 2 + 1
    p0_id, p1_id = _pid(p0), _pid(p1)

    consumed = []
    p0_wins, p1_wins = 0, 0

    for record in records:
        rp0_id, rp1_id = (_pid(v) for v in record.profile_pair)
        if (rp0_id, rp1_id) == (p0_id, p1_id):
            p0_wins += 1
            consumed.append(record)
        elif (rp0_id, rp1_id) == (p1_id, p0_id):
            p1_wins += 1
            consumed.append(record)
        else:
            continue
        if win_score in (p0_wins, p1_wins):
            break

    for record in consumed:
        records.remove(record)  # will remove the first one only so this is fine

    return p0_wins, p1_wins, consumed


_STAR = "⭐"


def _annotate(consumed, category, p0, p1):
    title = f"{p0[1]} vs {p1[1]}"
    for record in consumed:
        record.category = category
        record.match_title = title
    return [record.replay_hash for record in consumed if record.replay_hash]


def get_playoff2(n, players, records, label="TieBreaker"):
    """best of N with 2 players"""

    p0, p1 = players
    p0_wins, p1_wins, consumed = _extract_records(records, p0, p1, n)
    win_score = n // 2 + 1
    if win_score in {p0_wins, p1_wins}:
        win_status = (_STAR, None) if p0_wins == win_score else (None, _STAR)
    else:
        win_status = (None, None)
    replay_hashes = _annotate(consumed, label, p0, p1)
    return [
        (label, win_status, (p0, p1), (p0_wins, p1_wins), replay_hashes),
    ]


_GOLD, _SILVER, _BRONZE = "🥇", "🥈", "🥉"


def get_playoff4(n, players, records):
    """best of N with 4 players"""

    p0, p1, p2, p3 = players

    p0_wins, p3_wins, p0_p3_games = _extract_records(records, p0, p3, n)
    p1_wins, p2_wins, p1_p2_games = _extract_records(records, p1, p2, n)
    semi_wins = [p0_wins, p1_wins, p2_wins, p3_wins]
    semi_scores = dict(zip(players, semi_wins))

    matchups = [
        ("Semi-finals", (None, None), (p0, p3), (p0_wins, p3_wins), _annotate(p0_p3_games, "Semi-finals", p0, p3)),
        ("Semi-finals", (None, None), (p1, p2), (p1_wins, p2_wins), _annotate(p1_p2_games, "Semi-finals", p1, p2)),
    ]

    win_score = n // 2 + 1
    if semi_wins.count(win_score) != 2:
        return matchups

    fp0, fp1 = fp = {p for p, score in semi_scores.items() if score == win_score}
    bp0, bp1 = semi_scores.keys() - fp

    # Bronze
    bp0_wins, bp1_wins, bronze_games = _extract_records(records, bp0, bp1, n)
    if win_score in {bp0_wins, bp1_wins}:
        bronze_status = (_BRONZE, None) if bp0_wins == win_score else (None, _BRONZE)
    else:
        bronze_status = (None, None)
    matchups.append(
        ("3rd Place", bronze_status, (bp0, bp1), (bp0_wins, bp1_wins), _annotate(bronze_games, "3rd Place", bp0, bp1))
    )

    # Finale
    fp0_wins, fp1_wins, finale_games = _extract_records(records, fp0, fp1, n)
    if win_score in {fp0_wins, fp1_wins}:
        finale_status = (_GOLD, _SILVER) if fp0_wins == win_score else (_SILVER, _GOLD)
    else:
        finale_status = (None, None)
    matchups.append(
        ("Final", finale_status, (fp0, fp1), (fp0_wins, fp1_wins), _annotate(finale_games, "Final", fp0, fp1))
    )

    return matchups


def _run():
    god = "goat"
    zxg = "ZxGanon"
    mrk = "Morkel"
    ilm = "I Like Men"

    players2 = [ilm, zxg]
    players4 = [god, mrk, ilm, zxg]

    T = PlayoffOutcome
    records = (
        # fake tie breaker
        T(zxg, ilm),
        T(ilm, zxg),
        T(ilm, zxg),
        # finale
        T(god, zxg),
        T(god, zxg),
        T(god, zxg),
        T(zxg, ilm),
        T(ilm, zxg),
        T(ilm, zxg),
        T(zxg, ilm),
        T(ilm, zxg),
        T(god, mrk),
        T(mrk, god),
        T(mrk, god),
        T(god, mrk),
        T(god, mrk),
        T(ilm, mrk),
        T(mrk, ilm),
        T(mrk, ilm),
        T(ilm, mrk),
        T(mrk, ilm),
    )

    print(get_playoff2(3, players2, records))
    print(get_playoff4(5, players4, records))


if __name__ == "__main__":
    _run()
