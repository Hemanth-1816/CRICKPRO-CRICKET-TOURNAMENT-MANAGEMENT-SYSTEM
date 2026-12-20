from flask import Blueprint, request, jsonify, g
from db import get_connection
from auth_utils import require_auth
from utils.commentary import build_commentary
from utils.nrr import calc_nrr
from routes.matches import team_has_min_players
from routes.tournament import assert_owns_tournament

scoring_bp = Blueprint('scoring', __name__)


@scoring_bp.route('/<int:match_id>/start-innings', methods=['POST'])
@require_auth
def start_innings(match_id):
    data = request.get_json() or {}
    innings_number = data.get('innings_number')
    batting_team_id = data.get('batting_team_id')
    bowling_team_id = data.get('bowling_team_id')
    if innings_number not in (1, 2):
        return jsonify({'error': 'Innings number must be 1 or 2.'}), 400

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT is_locked, overs, team1_id, team2_id, tournament_id FROM matches WHERE match_id=%s', (match_id,))
            match = cur.fetchone()
        if not match:
            return jsonify({'error': 'Match not found.'}), 404
        if match['is_locked']:
            return jsonify({'error': 'This match is already finalized. No changes allowed.'}), 400
        if match['tournament_id'] and not assert_owns_tournament(conn, g.user['user_id'], match['tournament_id']):
            return jsonify({'error': 'Only the tournament organizer can manage this match.'}), 403

        with conn.cursor() as cur:
            cur.execute(
                'SELECT innings_id FROM innings WHERE match_id=%s AND innings_number=%s',
                (match_id, innings_number)
            )
            if cur.fetchone():
                return jsonify({'error': f'Innings {innings_number} has already been started.'}), 409

            if innings_number == 2:
                cur.execute(
                    'SELECT * FROM innings WHERE match_id=%s AND innings_number=1',
                    (match_id,)
                )
                first_innings = cur.fetchone()
                if not first_innings:
                    return jsonify({'error': 'Start the first innings before starting the second.'}), 409
                cur.execute(
                    '''SELECT COUNT(CASE WHEN extra_type NOT IN ('wide','noball')
                                         THEN 1 END) AS legal_balls
                       FROM deliveries WHERE innings_id=%s''',
                    (first_innings['innings_id'],)
                )
                if cur.fetchone()['legal_balls'] < match['overs'] * 6 and not _is_all_out(conn, match_id, first_innings):
                    return jsonify({'error': 'The first innings must complete its overs before the second innings starts.'}), 409
                if batting_team_id == first_innings['batting_team_id']:
                    return jsonify({'error': 'The other team must bat in the second innings.'}), 400
                if {batting_team_id, bowling_team_id} != {match['team1_id'], match['team2_id']}:
                    return jsonify({'error': 'Select both teams from this match.'}), 400

        # RELAXED RULE ENFORCED HERE: both teams need >= 1 playing_xi player,
        # not exactly 11, before an innings can start.
        if not team_has_min_players(conn, match_id, batting_team_id):
            return jsonify({'error': 'Batting team needs at least 1 registered player to play.'}), 400
        if not team_has_min_players(conn, match_id, bowling_team_id):
            return jsonify({'error': 'Bowling team needs at least 1 registered player to play.'}), 400

        with conn.cursor() as cur:
            cur.execute(
                '''INSERT INTO innings (match_id, innings_number, batting_team_id, bowling_team_id)
                   VALUES (%s, %s, %s, %s)''',
                (match_id, innings_number, batting_team_id, bowling_team_id)
            )
            innings_id = cur.lastrowid
            cur.execute("UPDATE matches SET status='live' WHERE match_id=%s", (match_id,))
            target_runs = None
            if innings_number == 2:
                cur.execute(
                    'SELECT total_runs FROM innings WHERE match_id=%s AND innings_number=1',
                    (match_id,)
                )
                first_innings = cur.fetchone()
                if first_innings:
                    target_runs = first_innings['total_runs'] + 1
        return jsonify({'innings_id': innings_id, 'target_runs': target_runs}), 201
    finally:
        conn.close()


@scoring_bp.route('/<int:match_id>/current-innings', methods=['GET'])
@require_auth
def get_current_innings(match_id):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                '''SELECT m.match_id, m.overs, m.status, m.is_locked, m.tournament_id, m.match_type,
                          m.super_over_of_match_id,
                          m.team1_id, m.team2_id,
                          m.winner_team_id, m.result_note,
                          m.player_of_match_id, t1.team_name AS team1_name, t2.team_name AS team2_name,
                          p.full_name AS player_of_match_name
                   FROM matches m JOIN teams t1 ON t1.team_id=m.team1_id
                   JOIN teams t2 ON t2.team_id=m.team2_id
                   LEFT JOIN player_profiles p ON p.player_id=m.player_of_match_id
                   WHERE m.match_id=%s''',
                (match_id,)
            )
            match = cur.fetchone()
            if not match:
                return jsonify({'error': 'Match not found.'}), 404
            cur.execute(
                'SELECT * FROM innings WHERE match_id=%s ORDER BY innings_number DESC LIMIT 1',
                (match_id,)
            )
            innings = cur.fetchone()
            if not innings:
                return jsonify({'error': 'No innings has been started for this match.'}), 404
            cur.execute(
                '''SELECT delivery_id, over_number, ball_number, batsman_id, non_striker_id, bowler_id, runs_batter,
                          extra_runs, extra_type, is_wicket, wicket_type, dismissed_player_id
                   FROM deliveries WHERE innings_id=%s ORDER BY delivery_id DESC LIMIT 1''',
                (innings['innings_id'],)
            )
            last_delivery = cur.fetchone()
            cur.execute(
                '''SELECT DISTINCT dismissed_player_id FROM deliveries
                   WHERE innings_id=%s AND is_wicket=TRUE AND wicket_type<>'retired_hurt'
                     AND dismissed_player_id IS NOT NULL''',
                (innings['innings_id'],)
            )
            dismissed_player_ids = [row['dismissed_player_id'] for row in cur.fetchall()]
            cur.execute(
                '''SELECT bowler_id,
                          COUNT(CASE WHEN extra_type NOT IN ('wide','noball')
                                     THEN 1 END) AS legal_balls
                   FROM deliveries WHERE innings_id=%s GROUP BY bowler_id''',
                (innings['innings_id'],)
            )
            bowler_legal_balls = {row['bowler_id']: row['legal_balls'] for row in cur.fetchall()}
            cur.execute(
                '''SELECT over_number, ball_number, commentary_text, is_wicket, runs_batter
                   FROM deliveries WHERE innings_id=%s ORDER BY delivery_id''',
                (innings['innings_id'],)
            )
            commentary = cur.fetchall()
            cur.execute(
                '''SELECT COUNT(CASE WHEN extra_type NOT IN ('wide','noball')
                                     THEN 1 END) AS legal_balls
                   FROM deliveries WHERE innings_id=%s''',
                (innings['innings_id'],)
            )
            innings_legal_balls = cur.fetchone()['legal_balls']
            target_runs = None
            if innings['innings_number'] == 2:
                cur.execute(
                    'SELECT total_runs FROM innings WHERE match_id=%s AND innings_number=1',
                    (match_id,)
                )
                first_innings = cur.fetchone()
                if first_innings:
                    target_runs = first_innings['total_runs'] + 1
            all_out = (
                innings_legal_balls < match['overs'] * 6
                and _is_all_out(conn, match_id, innings)
            )
            innings_complete = innings_legal_balls >= match['overs'] * 6 or all_out
        if innings['innings_number'] == 2 and match['status'] != 'completed':
            first_innings_complete = False
            with conn.cursor() as cur:
                cur.execute(
                    'SELECT * FROM innings WHERE match_id=%s AND innings_number=1',
                    (match_id,)
                )
                first_innings = cur.fetchone()
            if first_innings:
                first_innings_complete = (
                    _legal_balls_in_innings(conn, first_innings['innings_id']) >= match['overs'] * 6
                    or _is_all_out(conn, match_id, first_innings)
                )
            successful_chase = first_innings and innings['total_runs'] > first_innings['total_runs']
            if first_innings_complete and (innings_complete or successful_chase):
                result, error = _calculate_match_result(conn, match_id)
                if not error:
                    _save_match_result(conn, match, result)
                    match['status'] = 'completed'
                    match['winner_team_id'] = result['winner_team_id']
                    match['winner_name'] = result['winner_name']
                    match['result_note'] = result['result_note']
                    match['player_of_match_id'] = result['player_of_match_id']
                    match['player_of_match_name'] = result['player_of_match_name']
        return jsonify({
            'innings': innings,
                'innings_complete': match['status'] == 'completed' or innings_complete,
            'all_out': all_out,
            'legal_balls': innings_legal_balls,
            'overs_limit': match['overs'],
            'target_runs': target_runs,
            'match_result': ({
                'winner_team_id': match['winner_team_id'],
                'winner_name': match['team1_name'] if match['winner_team_id'] == match['team1_id'] else match['team2_name'] if match['winner_team_id'] == match['team2_id'] else None,
                'result_note': match['result_note'],
                'player_of_match_id': match['player_of_match_id'],
                'player_of_match_name': match['player_of_match_name'],
            } if match['status'] == 'completed' else None),
            'last_delivery': last_delivery,
            'dismissed_player_ids': dismissed_player_ids,
            'bowler_legal_balls': bowler_legal_balls,
            'commentary': commentary,
        })
    finally:
        conn.close()


@scoring_bp.route('/innings/<int:innings_id>/delivery', methods=['POST'])
@require_auth
def add_delivery(innings_id):
    b = request.get_json() or {}
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                    '''SELECT i.innings_number, i.batting_team_id, i.total_wickets,
                              m.match_id, m.is_locked, m.ball_type, m.overs,
                              m.tournament_id, m.match_type, m.super_over_of_match_id
                   FROM innings i JOIN matches m ON m.match_id = i.match_id
                   WHERE i.innings_id=%s''',
                (innings_id,)
            )
            row = cur.fetchone()
        if not row:
            return jsonify({'error': 'Innings not found.'}), 404
        if row['is_locked']:
            return jsonify({'error': 'This match is finalized. No changes allowed.'}), 400
        if row['tournament_id'] and not assert_owns_tournament(conn, g.user['user_id'], row['tournament_id']):
            return jsonify({'error': 'Only the tournament organizer can manage this match.'}), 403
        if b.get('is_wicket') and b.get('wicket_type') == 'lbw' and row['ball_type'] == 'tennis':
            return jsonify({'error': 'No LBW dismissals in tennis-ball matches.'}), 400
        wicket_type = b.get('wicket_type') if b.get('is_wicket') else None
        runs_batter = b.get('runs_batter', 0)
        if b.get('is_wicket') and runs_batter in (4, 6) and wicket_type != 'retired_hurt':
            return jsonify({'error': 'After a four or six, only retired hurt can be recorded.'}), 400
        if b.get('is_wicket') and runs_batter > 0 and runs_batter not in (4, 6) and wicket_type not in ('runout', 'retired_hurt'):
            return jsonify({
                'error': 'When runs are scored off the bat, only run out or retired hurt can be recorded.'
            }), 400
        if b.get('is_wicket') and b.get('dismissed_player_id') not in (
            b.get('batsman_id'), b.get('non_striker_id')
        ):
            return jsonify({'error': 'Select either the striker or non-striker as the dismissed player.'}), 400
        requires_fielder = wicket_type in ('caught', 'runout', 'stumped')
        fielder_id = b.get('fielder_id') if requires_fielder else None
        if requires_fielder and not fielder_id:
            return jsonify({'error': 'Select a fielder for this wicket.'}), 400

        with conn.cursor() as cur:
            cur.execute(
                '''SELECT COUNT(CASE WHEN extra_type NOT IN ('wide','noball')
                                     THEN 1 END) AS legal_balls
                   FROM deliveries WHERE innings_id=%s''',
                (innings_id,)
            )
            innings_legal_balls = cur.fetchone()['legal_balls']
        if innings_legal_balls >= row['overs'] * 6:
            return jsonify({'error': 'This innings is complete. Start the next innings.'}), 409
        if _is_all_out(conn, row['match_id'], row):
            return jsonify({'error': 'This innings is complete because the batting team is all out.'}), 409

        over_number = b.get('over_number')
        ball_number = b.get('ball_number')
        if (not isinstance(over_number, int) or isinstance(over_number, bool)
                or not isinstance(ball_number, int) or isinstance(ball_number, bool)
                or over_number < 0 or over_number >= row['overs']
                or ball_number < 1 or ball_number > 6):
            return jsonify({'error': f'Enter a valid over and ball number within the {row["overs"]}-over innings.'}), 400

        with conn.cursor() as cur:
            cur.execute(
                '''SELECT over_number, ball_number, extra_type FROM deliveries
                   WHERE innings_id=%s ORDER BY delivery_id DESC LIMIT 1''',
                (innings_id,)
            )
            last_delivery = cur.fetchone()
        if last_delivery is None:
            expected_over, expected_ball = 0, 1
        elif last_delivery['extra_type'] in ('wide', 'noball'):
            expected_over, expected_ball = last_delivery['over_number'], last_delivery['ball_number']
        elif last_delivery['ball_number'] < 6:
            expected_over, expected_ball = last_delivery['over_number'], last_delivery['ball_number'] + 1
        else:
            expected_over, expected_ball = last_delivery['over_number'] + 1, 1
        if (over_number, ball_number) != (expected_over, expected_ball):
            return jsonify({
                'error': f'Next delivery must be over {expected_over}, ball {expected_ball}.'
            }), 409

        max_bowler_overs = (row['overs'] + 4) // 5
        max_bowler_legal_balls = max_bowler_overs * 6
        with conn.cursor() as cur:
            cur.execute(
                '''SELECT COUNT(CASE WHEN extra_type NOT IN ('wide','noball')
                                     THEN 1 END) AS legal_balls
                   FROM deliveries WHERE innings_id=%s AND bowler_id=%s''',
                (innings_id, b.get('bowler_id'))
            )
            bowler_legal_balls = cur.fetchone()['legal_balls']
        if bowler_legal_balls >= max_bowler_legal_balls:
            return jsonify({
                'error': f'This bowler has completed the maximum of {max_bowler_overs} over(s). Select another bowler.'
            }), 400

        with conn.cursor() as cur:
            cur.execute(
                '''INSERT INTO deliveries
                   (innings_id, over_number, ball_number, batsman_id, non_striker_id, bowler_id,
                    runs_batter, extra_type, extra_runs, is_wicket, wicket_type, dismissed_player_id, fielder_id)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)''',
                (innings_id, b.get('over_number'), b.get('ball_number'), b.get('batsman_id'),
                 b.get('non_striker_id'), b.get('bowler_id'), b.get('runs_batter', 0),
                 b.get('extra_type', 'none'), b.get('extra_runs', 0), bool(b.get('is_wicket')),
                  wicket_type, b.get('dismissed_player_id'), fielder_id)
            )
            delivery_id = cur.lastrowid

            ids = [x for x in [b.get('batsman_id'), b.get('bowler_id'),
                                b.get('dismissed_player_id'), fielder_id] if x]
            names = {}
            if ids:
                fmt = ','.join(['%s'] * len(ids))
                cur.execute(f'SELECT player_id, full_name FROM player_profiles WHERE player_id IN ({fmt})', ids)
                for r in cur.fetchall():
                    names[r['player_id']] = r['full_name']

            commentary = build_commentary({
                'batsman_name': names.get(b.get('batsman_id')),
                'bowler_name': names.get(b.get('bowler_id')),
                'runs_batter': b.get('runs_batter', 0),
                'extra_type': b.get('extra_type', 'none'),
                'is_wicket': bool(b.get('is_wicket')),
                'wicket_type': b.get('wicket_type'),
                'dismissed_name': names.get(b.get('dismissed_player_id')),
                'fielder_name': names.get(fielder_id),
            })
            cur.execute('UPDATE deliveries SET commentary_text=%s WHERE delivery_id=%s', (commentary, delivery_id))

            cur.execute(
                '''SELECT
                     COALESCE(SUM(runs_batter + extra_runs),0) AS total_runs,
                     SUM(is_wicket AND wicket_type <> 'retired_hurt') AS total_wickets,
                     COUNT(CASE WHEN extra_type NOT IN ('wide','noball') THEN 1 END) AS legal_balls
                   FROM deliveries WHERE innings_id=%s''',
                (innings_id,)
            )
            totals = cur.fetchone()
            legal_balls = totals['legal_balls'] or 0
            overs_played = round(legal_balls // 6 + (legal_balls % 6) / 10, 1)
            cur.execute(
                '''SELECT COUNT(CASE WHEN extra_type NOT IN ('wide','noball')
                                     THEN 1 END) AS legal_balls
                   FROM deliveries WHERE innings_id=%s AND bowler_id=%s''',
                (innings_id, b.get('bowler_id'))
            )
            bowler_legal_balls = cur.fetchone()['legal_balls']

            cur.execute(
                'UPDATE innings SET total_runs=%s, total_wickets=%s, overs_played=%s WHERE innings_id=%s',
                (totals['total_runs'], totals['total_wickets'] or 0, overs_played, innings_id)
            )

        with conn.cursor() as cur:
            cur.execute('SELECT * FROM innings WHERE innings_id=%s', (innings_id,))
            current_innings = cur.fetchone()
        all_out = (
            legal_balls < row['overs'] * 6
            and _is_all_out(conn, row['match_id'], current_innings)
        )
        innings_complete = legal_balls >= row['overs'] * 6 or all_out
        target_runs = None
        if row['innings_number'] == 2:
            with conn.cursor() as cur:
                cur.execute('SELECT total_runs FROM innings WHERE match_id=%s AND innings_number=1', (row['match_id'],))
                first_innings = cur.fetchone()
            if first_innings:
                target_runs = first_innings['total_runs'] + 1
            innings_complete = innings_complete or (first_innings and totals['total_runs'] > first_innings['total_runs'])

        match_result = None
        if row['innings_number'] == 2 and innings_complete:
            match_result, result_error = _calculate_match_result(conn, row['match_id'])
            if not result_error:
                _save_match_result(conn, row, match_result)
            else:
                match_result = None

        return jsonify({
            'delivery_id': delivery_id,
            'commentary': commentary,
            'innings_totals': {
                'runs': totals['total_runs'],
                'wickets': totals['total_wickets'] or 0,
                'overs': overs_played,
            },
            'innings_complete': bool(innings_complete),
            'all_out': all_out,
            'innings_number': row['innings_number'],
            'legal_balls': legal_balls,
            'target_runs': target_runs,
            'bowler_legal_balls': bowler_legal_balls,
            'match_complete': match_result is not None,
            'match_result': match_result,
        }), 201
    finally:
        conn.close()


@scoring_bp.route('/innings/<int:innings_id>/scorecard', methods=['GET'])
@require_auth
def scorecard(innings_id):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT * FROM innings WHERE innings_id=%s', (innings_id,))
            innings = cur.fetchone()
        if not innings:
            return jsonify({'error': 'Innings not found.'}), 404

        with conn.cursor() as cur:
            cur.execute(
                '''SELECT p.player_id, p.full_name,
                     SUM(d.runs_batter) AS runs,
                     SUM(CASE WHEN d.extra_type <> 'wide' THEN 1 ELSE 0 END) AS balls_faced,
                     SUM(d.runs_batter = 4) AS fours,
                     SUM(d.runs_batter = 6) AS sixes,
                     MAX(CASE WHEN d.is_wicket AND d.dismissed_player_id = p.player_id THEN d.wicket_type ELSE NULL END) AS how_out
                   FROM deliveries d JOIN player_profiles p ON p.player_id = d.batsman_id
                   WHERE d.innings_id=%s GROUP BY p.player_id, p.full_name''',
                (innings_id,)
            )
            batting = cur.fetchall()

            cur.execute(
                '''SELECT p.player_id, p.full_name,
                     COUNT(CASE WHEN d.extra_type NOT IN ('wide','noball') THEN 1 END) AS legal_balls,
                     SUM(d.runs_batter + d.extra_runs) AS runs_conceded,
                     SUM(d.is_wicket AND d.wicket_type <> 'runout') AS wickets
                   FROM deliveries d JOIN player_profiles p ON p.player_id = d.bowler_id
                   WHERE d.innings_id=%s GROUP BY p.player_id, p.full_name''',
                (innings_id,)
            )
            bowling = cur.fetchall()

            cur.execute(
                '''SELECT over_number, ball_number, commentary_text FROM deliveries
                   WHERE innings_id=%s ORDER BY delivery_id DESC LIMIT 20''',
                (innings_id,)
            )
            commentary = cur.fetchall()

        return jsonify({'innings': innings, 'batting': batting, 'bowling': bowling, 'recent_commentary': commentary})
    finally:
        conn.close()


def _legal_balls_in_innings(conn, innings_id):
    with conn.cursor() as cur:
        cur.execute(
            '''SELECT COUNT(CASE WHEN extra_type NOT IN ('wide','noball')
                                 THEN 1 END) AS legal_balls
               FROM deliveries WHERE innings_id=%s''',
            (innings_id,)
        )
        return cur.fetchone()['legal_balls']


def _is_all_out(conn, match_id, innings):
    with conn.cursor() as cur:
        cur.execute(
            'SELECT COUNT(*) AS player_count FROM match_squad WHERE match_id=%s AND team_id=%s AND is_playing_xi=TRUE',
            (match_id, innings['batting_team_id'])
        )
        player_count = cur.fetchone()['player_count']
    return player_count > 0 and innings['total_wickets'] >= player_count - 1


def _player_of_the_match(conn, match_id):
    with conn.cursor() as cur:
        cur.execute(
            '''SELECT ms.player_id, p.full_name FROM match_squad ms
               JOIN player_profiles p ON p.player_id=ms.player_id
               WHERE ms.match_id=%s AND ms.is_playing_xi=TRUE''',
            (match_id,)
        )
        players = {row['player_id']: {'name': row['full_name'], 'runs': 0, 'wickets': 0, 'fielding': 0, 'conceded': 0} for row in cur.fetchall()}
        queries = [
            ('''SELECT d.batsman_id AS player_id, SUM(d.runs_batter) AS value
                FROM deliveries d JOIN innings i ON i.innings_id=d.innings_id
                WHERE i.match_id=%s GROUP BY d.batsman_id''', 'runs'),
            ('''SELECT d.bowler_id AS player_id,
                       SUM(d.is_wicket AND d.wicket_type NOT IN ('runout','retired_hurt')) AS wickets,
                       SUM(d.runs_batter + d.extra_runs) AS conceded
                FROM deliveries d JOIN innings i ON i.innings_id=d.innings_id
                WHERE i.match_id=%s GROUP BY d.bowler_id''', 'bowling'),
            ('''SELECT d.fielder_id AS player_id, COUNT(*) AS value
                FROM deliveries d JOIN innings i ON i.innings_id=d.innings_id
                WHERE i.match_id=%s AND d.fielder_id IS NOT NULL
                  AND d.wicket_type IN ('caught','stumped','runout')
                GROUP BY d.fielder_id''', 'fielding'),
        ]
        for query, category in queries:
            cur.execute(query, (match_id,))
            for row in cur.fetchall():
                player = players.get(row['player_id'])
                if not player:
                    continue
                if category == 'bowling':
                    player['wickets'] = row['wickets'] or 0
                    player['conceded'] = row['conceded'] or 0
                else:
                    player[category] = row['value'] or 0

    if not players:
        return None, None
    winner = max(
        players.items(),
        key=lambda item: (
            float(item[1]['runs'] or 0) + float(item[1]['wickets'] or 0) * 20
            + float(item[1]['fielding'] or 0) * 10 - float(item[1]['conceded'] or 0) * 0.25,
            item[1]['runs'],
            item[1]['wickets'],
            item[1]['fielding'],
            item[1]['name'],
        )
    )
    return winner[0], winner[1]['name']


def _calculate_match_result(conn, match_id):
    with conn.cursor() as cur:
        cur.execute(
            '''SELECT m.match_id, m.overs, m.team1_id, m.team2_id,
                      t1.team_name AS team1_name, t2.team_name AS team2_name
               FROM matches m JOIN teams t1 ON t1.team_id=m.team1_id
               JOIN teams t2 ON t2.team_id=m.team2_id WHERE m.match_id=%s''',
            (match_id,)
        )
        match = cur.fetchone()
        cur.execute('SELECT * FROM innings WHERE match_id=%s ORDER BY innings_number', (match_id,))
        innings = cur.fetchall()

    if not match or len(innings) < 2:
        return None, 'Both innings must be played before the match can be finalized.'

    first, second = innings[0], innings[1]
    first_complete = _legal_balls_in_innings(conn, first['innings_id']) >= match['overs'] * 6 or _is_all_out(conn, match_id, first)
    if not first_complete:
        return None, 'The first innings is not complete yet.'
    second_complete = (
        _legal_balls_in_innings(conn, second['innings_id']) >= match['overs'] * 6
        or second['total_runs'] > first['total_runs']
        or _is_all_out(conn, match_id, second)
    )
    if not second_complete:
        return None, 'The second innings is not complete yet.'

    first_batting = first['batting_team_id']
    second_batting = second['batting_team_id']
    first_name = match['team1_name'] if first_batting == match['team1_id'] else match['team2_name']
    second_name = match['team1_name'] if second_batting == match['team1_id'] else match['team2_name']
    if second['total_runs'] > first['total_runs']:
        winner_team_id = second_batting
        with conn.cursor() as cur:
            cur.execute(
                'SELECT COUNT(*) AS player_count FROM match_squad WHERE match_id=%s AND team_id=%s AND is_playing_xi=TRUE',
                (match_id, second_batting)
            )
            player_count = cur.fetchone()['player_count']
        wickets_remaining = max(0, player_count - 1 - second['total_wickets'])
        result_note = f'{second_name} won by {wickets_remaining} wicket(s).'
    elif first['total_runs'] > second['total_runs']:
        winner_team_id = first_batting
        result_note = f'{first_name} won by {first["total_runs"] - second["total_runs"]} runs.'
    else:
        winner_team_id = None
        result_note = 'Match tied.'

    player_of_match_id, player_of_match_name = _player_of_the_match(conn, match_id)
    return {
        'winner_team_id': winner_team_id,
        'winner_name': first_name if winner_team_id == first_batting else second_name if winner_team_id == second_batting else None,
        'result_note': result_note,
        'player_of_match_id': player_of_match_id,
        'player_of_match_name': player_of_match_name,
    }, None


def _save_match_result(conn, match, result):
    conn.begin()
    try:
        with conn.cursor() as cur:
            cur.execute(
                'SELECT status, is_locked FROM matches WHERE match_id=%s FOR UPDATE',
                (match['match_id'],)
            )
            current_match = cur.fetchone()
            if current_match['status'] == 'completed' or current_match['is_locked']:
                conn.commit()
                return
            cur.execute(
                '''UPDATE matches SET status='completed', is_locked=TRUE,
                   winner_team_id=%s, result_note=%s, player_of_match_id=%s WHERE match_id=%s''',
                (result['winner_team_id'], result['result_note'], result['player_of_match_id'], match['match_id'])
            )
        if match['tournament_id'] and match['match_type'] == 'league':
            with conn.cursor() as cur:
                cur.execute('SELECT * FROM innings WHERE match_id=%s ORDER BY innings_number', (match['match_id'],))
                innings = cur.fetchall()
            first, second = innings[0], innings[1]
            team1_batting = first if first['batting_team_id'] == match['team1_id'] else second
            team1_bowling = second if first['batting_team_id'] == match['team1_id'] else first
            winner_id = result['winner_team_id']
            team1_outcome = 'win' if winner_id == match['team1_id'] else 'loss' if winner_id else 'tie'
            team2_outcome = 'win' if winner_id == match['team2_id'] else 'loss' if winner_id else 'tie'
            _update_points(conn, match['tournament_id'], match['team1_id'], team1_batting['total_runs'], team1_batting['overs_played'], team1_bowling['total_runs'], team1_bowling['overs_played'], team1_outcome)
            _update_points(conn, match['tournament_id'], match['team2_id'], team1_bowling['total_runs'], team1_bowling['overs_played'], team1_batting['total_runs'], team1_batting['overs_played'], team2_outcome)
        elif match.get('super_over_of_match_id') and result['winner_team_id']:
            with conn.cursor() as cur:
                cur.execute(
                    '''SELECT tournament_id, match_type, team1_id, team2_id, result_note
                       FROM matches WHERE match_id=%s''',
                    (match['super_over_of_match_id'],)
                )
                tied_match = cur.fetchone()
            if (tied_match and tied_match['tournament_id']
                    and tied_match['match_type'] == 'league'
                    and tied_match['result_note'] == 'Match tied.'):
                winner_team_id = result['winner_team_id']
                loser_team_id = (
                    tied_match['team2_id'] if winner_team_id == tied_match['team1_id']
                    else tied_match['team1_id']
                )
                with conn.cursor() as cur:
                    cur.execute(
                        '''UPDATE points_table
                           SET tied=GREATEST(tied-1,0), points=GREATEST(points-1,0)
                           WHERE tournament_id=%s AND team_id IN (%s,%s)''',
                        (tied_match['tournament_id'], tied_match['team1_id'], tied_match['team2_id'])
                    )
                    cur.execute(
                        '''UPDATE points_table SET won=won+1, points=points+2
                           WHERE tournament_id=%s AND team_id=%s''',
                        (tied_match['tournament_id'], winner_team_id)
                    )
                    cur.execute(
                        '''UPDATE points_table SET lost=lost+1
                           WHERE tournament_id=%s AND team_id=%s''',
                        (tied_match['tournament_id'], loser_team_id)
                    )
        conn.commit()
    except Exception:
        conn.rollback()
        raise


@scoring_bp.route('/<int:match_id>/finalize', methods=['POST'])
@require_auth
def finalize_match(match_id):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT * FROM matches WHERE match_id=%s', (match_id,))
            match = cur.fetchone()
        if not match:
            return jsonify({'error': 'Match not found.'}), 404
        if match['is_locked']:
            return jsonify({'error': 'Already finalized.'}), 400
        if match['tournament_id'] and not assert_owns_tournament(conn, g.user['user_id'], match['tournament_id']):
            return jsonify({'error': 'Only the tournament organizer can manage this match.'}), 403
        result, error = _calculate_match_result(conn, match_id)
        if error:
            return jsonify({'error': error}), 409
        _save_match_result(conn, match, result)
        return jsonify({'message': 'Match finalized.', 'result': result})
    finally:
        conn.close()


def _update_points(conn, tournament_id, team_id, runs_for, overs_for, runs_against, overs_against, outcome):
    with conn.cursor() as cur:
        cur.execute('SELECT * FROM points_table WHERE tournament_id=%s AND team_id=%s', (tournament_id, team_id))
        row = cur.fetchone()
        played = row['played'] + 1
        won = row['won'] + (1 if outcome == 'win' else 0)
        lost = row['lost'] + (1 if outcome == 'loss' else 0)
        tied = row['tied'] + (1 if outcome == 'tie' else 0)
        points = row['points'] + (2 if outcome == 'win' else 1 if outcome == 'tie' else 0)
        total_runs_for = row['runs_scored'] + runs_for
        total_overs_for = float(row['overs_faced']) + float(overs_for)
        total_runs_against = row['runs_conceded'] + runs_against
        total_overs_against = float(row['overs_bowled']) + float(overs_against)
        nrr = calc_nrr(total_runs_for, total_overs_for, total_runs_against, total_overs_against)

        cur.execute(
            '''UPDATE points_table SET played=%s, won=%s, lost=%s, tied=%s, points=%s,
               runs_scored=%s, overs_faced=%s, runs_conceded=%s, overs_bowled=%s, net_run_rate=%s
               WHERE tournament_id=%s AND team_id=%s''',
            (played, won, lost, tied, points, total_runs_for, total_overs_for,
             total_runs_against, total_overs_against, nrr, tournament_id, team_id)
        )