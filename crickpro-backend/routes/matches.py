from datetime import datetime, timedelta
from flask import Blueprint, request, jsonify, g
from db import get_connection
from auth_utils import require_auth
from routes.tournament import assert_owns_tournament

matches_bp = Blueprint('matches', __name__)


@matches_bp.route('/schedule-league', methods=['POST'])
@require_auth
def schedule_league():
    data = request.get_json() or {}
    tournament_id = data.get('tournament_id')
    start_date = data.get('start_date')
    venue = data.get('venue')
    days_between_matches = int(data.get('days_between_matches', 1))

    conn = get_connection()
    try:
        if not assert_owns_tournament(conn, g.user['user_id'], tournament_id):
            return jsonify({'error': 'Only the organizer of this tournament can do that.'}), 403

        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) AS match_count FROM matches WHERE tournament_id=%s AND match_type='league'",
                (tournament_id,)
            )
            if cur.fetchone()['match_count']:
                return jsonify({'error': 'League fixtures have already been scheduled for this tournament.'}), 409

            cur.execute('SELECT * FROM tournaments WHERE tournament_id=%s', (tournament_id,))
            tournament = cur.fetchone()
            cur.execute('SELECT team_id FROM teams WHERE tournament_id=%s', (tournament_id,))
            teams = cur.fetchall()

        if len(teams) < 2:
            return jsonify({'error': 'Need at least 2 registered teams to schedule.'}), 400

        fixtures = []
        for i in range(len(teams)):
            for j in range(i + 1, len(teams)):
                fixtures.append((teams[i]['team_id'], teams[j]['team_id']))

        match_date = datetime.strptime(start_date, '%Y-%m-%d')
        with conn.cursor() as cur:
            for team1, team2 in fixtures:
                cur.execute(
                    '''INSERT INTO matches
                       (tournament_id, match_type, team1_id, team2_id, overs, ball_type, venue, match_datetime)
                       VALUES (%s, 'league', %s, %s, %s, %s, %s, %s)''',
                    (tournament_id, team1, team2, tournament['overs_per_match'],
                     tournament['ball_type'], venue, match_date)
                )
                match_date += timedelta(days=days_between_matches)

            for t in teams:
                cur.execute(
                    'INSERT IGNORE INTO points_table (tournament_id, team_id) VALUES (%s, %s)',
                    (tournament_id, t['team_id'])
                )
            cur.execute("UPDATE tournaments SET status='league_stage' WHERE tournament_id=%s", (tournament_id,))

        return jsonify({'message': f'{len(fixtures)} league matches scheduled.'}), 201
    finally:
        conn.close()


@matches_bp.route('/tournament/<int:tournament_id>/schedule-league', methods=['DELETE'])
@require_auth
def undo_league_schedule(tournament_id):
    conn = get_connection()
    try:
        if not assert_owns_tournament(conn, g.user['user_id'], tournament_id):
            return jsonify({'error': 'Only the organizer of this tournament can do that.'}), 403

        with conn.cursor() as cur:
            cur.execute(
                '''SELECT COUNT(*) AS match_count,
                          SUM(CASE WHEN status <> 'scheduled' THEN 1 ELSE 0 END) AS started_count
                   FROM matches WHERE tournament_id=%s AND match_type='league' ''',
                (tournament_id,)
            )
            schedule = cur.fetchone()
            if not schedule['match_count']:
                return jsonify({'error': 'There are no league fixtures to undo.'}), 404
            if schedule['started_count']:
                return jsonify({'error': 'League fixtures cannot be undone after a match has started.'}), 409

            cur.execute(
                "SELECT COUNT(*) AS playoff_count FROM matches WHERE tournament_id=%s AND match_type<>'league'",
                (tournament_id,)
            )
            if cur.fetchone()['playoff_count']:
                return jsonify({'error': 'League fixtures cannot be undone after playoff fixtures have been generated.'}), 409

            cur.execute("DELETE FROM matches WHERE tournament_id=%s AND match_type='league'", (tournament_id,))
            cur.execute('DELETE FROM points_table WHERE tournament_id=%s', (tournament_id,))
            cur.execute("UPDATE tournaments SET status='setup' WHERE tournament_id=%s", (tournament_id,))

        return jsonify({'message': f"Removed {schedule['match_count']} league fixtures. You can schedule them again."})
    finally:
        conn.close()


@matches_bp.route('/standalone', methods=['POST'])
@require_auth
def standalone_match():
    
    from routes.tournament import get_or_create_admin
    data = request.get_json() or {}
    super_over_of_match_id = data.get('super_over_of_match_id')
    overs = data.get('overs')

    conn = get_connection()
    try:
        get_or_create_admin(conn, g.user['user_id'])  # not strictly required for standalone, kept for consistency
        parent_match = None
        super_over_number = None
        if super_over_of_match_id is not None:
            if not isinstance(overs, int) or isinstance(overs, bool) or overs not in (1, 2):
                return jsonify({'error': 'A Super Over must be 1 or 2 overs per innings.'}), 400
            conn.begin()
            with conn.cursor() as cur:
                cur.execute(
                    'SELECT * FROM matches WHERE match_id=%s FOR UPDATE',
                    (super_over_of_match_id,)
                )
                parent_match = cur.fetchone()
                if not parent_match:
                    conn.rollback()
                    return jsonify({'error': 'The tied match was not found.'}), 404
                if parent_match['tournament_id'] and not assert_owns_tournament(
                    conn, g.user['user_id'], parent_match['tournament_id']
                ):
                    conn.rollback()
                    return jsonify({'error': 'Only the tournament organizer can start a Super Over.'}), 403
                if (parent_match['status'] != 'completed'
                        or parent_match['winner_team_id'] is not None
                        or parent_match['result_note'] != 'Match tied.'
                        or parent_match['super_over_of_match_id'] is not None):
                    conn.rollback()
                    return jsonify({'error': 'A Super Over can only be started after a match is tied.'}), 409
                cur.execute(
                    '''SELECT match_id, status, winner_team_id, result_note FROM matches
                       WHERE super_over_of_match_id=%s ORDER BY super_over_number DESC LIMIT 1''',
                    (super_over_of_match_id,)
                )
                previous_super_over = cur.fetchone()
                if previous_super_over and (
                    previous_super_over['status'] != 'completed'
                    or previous_super_over['winner_team_id'] is not None
                    or previous_super_over['result_note'] != 'Match tied.'
                ):
                    conn.rollback()
                    return jsonify({'error': 'Complete and resolve the current Super Over before starting another.'}), 409
                cur.execute(
                    'SELECT COALESCE(MAX(super_over_number), 0) + 1 AS next_number FROM matches WHERE super_over_of_match_id=%s',
                    (super_over_of_match_id,)
                )
                super_over_number = cur.fetchone()['next_number']
            if {data.get('team1_id'), data.get('team2_id')} != {
                parent_match['team1_id'], parent_match['team2_id']
            }:
                conn.rollback()
                return jsonify({'error': 'A Super Over must use the same two teams as the tied match.'}), 400
            if data.get('ball_type') != parent_match['ball_type']:
                conn.rollback()
                return jsonify({'error': 'A Super Over must use the same ball type as the tied match.'}), 400

        with conn.cursor() as cur:
            cur.execute(
                '''INSERT INTO matches
                   (tournament_id, match_type, team1_id, team2_id, overs, ball_type, venue,
                    match_datetime, super_over_of_match_id, super_over_number)
                   VALUES (%s, 'standalone', %s, %s, %s, %s, %s, %s, %s, %s)''',
                (parent_match['tournament_id'] if parent_match else None,
                 data.get('team1_id'), data.get('team2_id'), overs,
                 data.get('ball_type'),
                 parent_match['venue'] if parent_match else data.get('venue'),
                 parent_match['match_datetime'] if parent_match else data.get('match_datetime'),
                 super_over_of_match_id, super_over_number)
            )
            match_id = cur.lastrowid
            if parent_match:
                cur.execute(
                    '''INSERT INTO match_squad (match_id, team_id, player_id, is_playing_xi)
                       SELECT %s, team_id, player_id, is_playing_xi
                       FROM match_squad WHERE match_id=%s''',
                    (match_id, super_over_of_match_id)
                )
                conn.commit()
            return jsonify({
                'match_id': match_id,
                'super_over_of_match_id': super_over_of_match_id,
                'super_over_number': super_over_number,
            }), 201
    finally:
        conn.close()


@matches_bp.route('/tournament/<int:tournament_id>', methods=['GET'])
@require_auth
def list_matches(tournament_id):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                  '''SELECT m.*, t1.team_name AS team1_name, t2.team_name AS team2_name,
                         i1.batting_team_id AS innings1_batting_team_id,
                         i1.total_runs AS innings1_runs, i1.total_wickets AS innings1_wickets,
                         i1.overs_played AS innings1_overs,
                         i2.batting_team_id AS innings2_batting_team_id,
                         i2.total_runs AS innings2_runs, i2.total_wickets AS innings2_wickets,
                         i2.overs_played AS innings2_overs,
                         (SELECT winner.team_name FROM matches so
                          JOIN teams winner ON winner.team_id=so.winner_team_id
                          WHERE so.super_over_of_match_id=m.match_id
                          ORDER BY so.super_over_number DESC LIMIT 1) AS super_over_winner_name,
                         (SELECT so.result_note FROM matches so
                          WHERE so.super_over_of_match_id=m.match_id
                          ORDER BY so.super_over_number DESC LIMIT 1) AS super_over_result_note,
                         (SELECT so.status FROM matches so
                          WHERE so.super_over_of_match_id=m.match_id
                          ORDER BY so.super_over_number DESC LIMIT 1) AS super_over_status,
                         (SELECT so.match_id FROM matches so
                          WHERE so.super_over_of_match_id=m.match_id
                          ORDER BY so.super_over_number DESC LIMIT 1) AS super_over_match_id
                   FROM matches m
                   JOIN teams t1 ON t1.team_id = m.team1_id
                   JOIN teams t2 ON t2.team_id = m.team2_id
                     LEFT JOIN innings i1 ON i1.match_id=m.match_id AND i1.innings_number=1
                     LEFT JOIN innings i2 ON i2.match_id=m.match_id AND i2.innings_number=2
                   WHERE m.tournament_id=%s AND m.super_over_of_match_id IS NULL
                   ORDER BY m.match_datetime''',
                (tournament_id,)
            )
            return jsonify(cur.fetchall())
    finally:
        conn.close()


@matches_bp.route('/<int:match_id>', methods=['GET'])
@require_auth
def get_match(match_id):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                '''SELECT m.*, t1.team_name AS team1_name, t2.team_name AS team2_name
                   FROM matches m
                   JOIN teams t1 ON t1.team_id = m.team1_id
                   JOIN teams t2 ON t2.team_id = m.team2_id
                   WHERE m.match_id=%s''',
                (match_id,)
            )
            row = cur.fetchone()
        if not row:
            return jsonify({'error': 'Match not found.'}), 404
        return jsonify(row)
    finally:
        conn.close()


@matches_bp.route('/<int:match_id>/details', methods=['GET'])
@require_auth
def get_match_details(match_id):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                '''SELECT m.*, t1.team_name AS team1_name, t2.team_name AS team2_name,
                          winner.team_name AS winner_name, pom.full_name AS player_of_match_name
                   FROM matches m
                   JOIN teams t1 ON t1.team_id=m.team1_id
                   JOIN teams t2 ON t2.team_id=m.team2_id
                   LEFT JOIN teams winner ON winner.team_id=m.winner_team_id
                   LEFT JOIN player_profiles pom ON pom.player_id=m.player_of_match_id
                   WHERE m.match_id=%s''',
                (match_id,)
            )
            match = cur.fetchone()
        if not match:
            return jsonify({'error': 'Match not found.'}), 404

        with conn.cursor() as cur:
            cur.execute(
                '''SELECT ms.team_id, p.player_id, p.full_name, p.player_role
                   FROM match_squad ms JOIN player_profiles p ON p.player_id=ms.player_id
                   WHERE ms.match_id=%s AND ms.is_playing_xi=TRUE
                   ORDER BY ms.team_id, p.full_name''',
                (match_id,)
            )
            teams = {
                match['team1_id']: {'team_id': match['team1_id'], 'team_name': match['team1_name'], 'playing_xi': []},
                match['team2_id']: {'team_id': match['team2_id'], 'team_name': match['team2_name'], 'playing_xi': []},
            }
            for player in cur.fetchall():
                teams[player['team_id']]['playing_xi'].append({
                    'player_id': player['player_id'],
                    'full_name': player['full_name'],
                    'player_role': player['player_role'],
                })

            cur.execute('SELECT * FROM innings WHERE match_id=%s ORDER BY innings_number', (match_id,))
            innings_rows = cur.fetchall()

        innings_details = []
        for innings in innings_rows:
            batting_team_id = innings['batting_team_id']
            bowling_team_id = innings['bowling_team_id']
            with conn.cursor() as cur:
                cur.execute(
                    '''SELECT p.player_id, p.full_name,
                              COALESCE(SUM(d.runs_batter),0) AS runs,
                              COUNT(CASE WHEN d.extra_type <> 'wide' THEN d.delivery_id END) AS balls_faced,
                              COUNT(d.delivery_id) AS deliveries_faced,
                              COALESCE(SUM(d.runs_batter=4),0) AS fours,
                              COALESCE(SUM(d.runs_batter=6),0) AS sixes
                       FROM match_squad ms JOIN player_profiles p ON p.player_id=ms.player_id
                       LEFT JOIN deliveries d ON d.innings_id=%s AND d.batsman_id=p.player_id
                       WHERE ms.match_id=%s AND ms.team_id=%s AND ms.is_playing_xi=TRUE
                       GROUP BY p.player_id,p.full_name ORDER BY p.full_name''',
                    (innings['innings_id'], match_id, batting_team_id)
                )
                batting = cur.fetchall()
                cur.execute(
                    '''SELECT d.dismissed_player_id, d.wicket_type,
                              bowler.full_name AS bowler_name, fielder.full_name AS fielder_name
                       FROM deliveries d
                       LEFT JOIN player_profiles bowler ON bowler.player_id=d.bowler_id
                       LEFT JOIN player_profiles fielder ON fielder.player_id=d.fielder_id
                       WHERE d.innings_id=%s AND d.is_wicket=TRUE AND d.dismissed_player_id IS NOT NULL
                       ORDER BY d.delivery_id''',
                    (innings['innings_id'],)
                )
                dismissals = {}
                for dismissal in cur.fetchall():
                    dismissals[dismissal['dismissed_player_id']] = dismissal
                for player in batting:
                    dismissal = dismissals.get(player['player_id'])
                    player['wicket_type'] = dismissal['wicket_type'] if dismissal else None
                    if not dismissal:
                        player['dismissal'] = None
                    elif dismissal['wicket_type'] == 'retired_hurt':
                        player['dismissal'] = 'retired hurt'
                    elif dismissal['wicket_type'] == 'caught':
                        fielder_name = dismissal['fielder_name'] or 'fielder'
                        bowler_name = dismissal['bowler_name'] or 'bowler'
                        player['dismissal'] = f'c {fielder_name} b {bowler_name}'
                    elif dismissal['wicket_type'] == 'runout':
                        fielder_name = dismissal['fielder_name']
                        player['dismissal'] = f'run out ({fielder_name})' if fielder_name else 'run out'
                    elif dismissal['wicket_type'] == 'stumped':
                        fielder_name = dismissal['fielder_name'] or 'keeper'
                        bowler_name = dismissal['bowler_name'] or 'bowler'
                        player['dismissal'] = f'st {fielder_name} b {bowler_name}'
                    elif dismissal['wicket_type'] == 'lbw':
                        player['dismissal'] = f'lbw b {dismissal["bowler_name"]}' if dismissal['bowler_name'] else 'lbw'
                    elif dismissal['wicket_type'] == 'bowled':
                        player['dismissal'] = f'b {dismissal["bowler_name"]}' if dismissal['bowler_name'] else 'bowled'
                    elif dismissal['wicket_type'] == 'hitwicket':
                        player['dismissal'] = f'hit wicket b {dismissal["bowler_name"]}' if dismissal['bowler_name'] else 'hit wicket'
                    else:
                        player['dismissal'] = dismissal['wicket_type'].replace('_', ' ')
                cur.execute(
                    '''SELECT p.player_id, p.full_name,
                              COUNT(CASE WHEN d.extra_type NOT IN ('wide','noball')
                                         THEN 1 END) AS legal_balls,
                              COALESCE(SUM(d.runs_batter + CASE
                                  WHEN d.extra_type IN ('bye','legbye') THEN 0
                                  ELSE d.extra_runs END),0) AS runs_conceded,
                              COALESCE(SUM(d.is_wicket AND d.wicket_type NOT IN ('runout','retired_hurt')),0) AS wickets
                       FROM match_squad ms JOIN player_profiles p ON p.player_id=ms.player_id
                       LEFT JOIN deliveries d ON d.innings_id=%s AND d.bowler_id=p.player_id
                       WHERE ms.match_id=%s AND ms.team_id=%s AND ms.is_playing_xi=TRUE
                       GROUP BY p.player_id,p.full_name ORDER BY p.full_name''',
                    (innings['innings_id'], match_id, bowling_team_id)
                )
                bowling = cur.fetchall()
                cur.execute(
                    '''SELECT p.player_id, p.full_name,
                              COALESCE(SUM(d.wicket_type='caught'),0) AS catches,
                              COALESCE(SUM(d.wicket_type='stumped'),0) AS stumpings,
                              COALESCE(SUM(d.wicket_type='runout'),0) AS runouts
                       FROM match_squad ms JOIN player_profiles p ON p.player_id=ms.player_id
                       LEFT JOIN deliveries d ON d.innings_id=%s AND d.fielder_id=p.player_id AND d.is_wicket=TRUE
                       WHERE ms.match_id=%s AND ms.team_id=%s AND ms.is_playing_xi=TRUE
                       GROUP BY p.player_id,p.full_name ORDER BY p.full_name''',
                    (innings['innings_id'], match_id, bowling_team_id)
                )
                fielding = cur.fetchall()

            innings_details.append({
                'innings': innings,
                'batting_team_name': teams[batting_team_id]['team_name'],
                'bowling_team_name': teams[bowling_team_id]['team_name'],
                'batting': batting,
                'bowling': bowling,
                'fielding': fielding,
            })

        related_match_id = match['super_over_of_match_id'] or match_id
        with conn.cursor() as cur:
            cur.execute(
                '''SELECT m.match_id, m.super_over_number, m.status, m.overs,
                          m.winner_team_id, m.result_note,
                          t1.team_name AS team1_name, t2.team_name AS team2_name,
                          winner.team_name AS winner_name
                   FROM matches m
                   JOIN teams t1 ON t1.team_id=m.team1_id
                   JOIN teams t2 ON t2.team_id=m.team2_id
                   LEFT JOIN teams winner ON winner.team_id=m.winner_team_id
                   WHERE m.super_over_of_match_id=%s
                   ORDER BY m.super_over_number''',
                (related_match_id,)
            )
            super_over_matches = cur.fetchall()

        return jsonify({
            'match': match,
            'teams': list(teams.values()),
            'innings': innings_details,
            'super_over_matches': super_over_matches,
        })
    finally:
        conn.close()


@matches_bp.route('/<int:match_id>', methods=['PATCH'])
@require_auth
def update_match(match_id):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT tournament_id FROM matches WHERE match_id=%s', (match_id,))
            row = cur.fetchone()
        if row and row['tournament_id'] and not assert_owns_tournament(conn, g.user['user_id'], row['tournament_id']):
            return jsonify({'error': 'Only the organizer of this tournament can do that.'}), 403

        data = request.get_json() or {}
        fields = ['venue', 'match_datetime', 'toss_winner_team_id', 'toss_decision', 'overs']
        updates, values = [], []
        for f in fields:
            if f in data:
                updates.append(f'{f}=%s')
                values.append(data[f])
        if not updates:
            return jsonify({'error': 'Nothing to update.'}), 400
        values.append(match_id)
        with conn.cursor() as cur:
            cur.execute(f"UPDATE matches SET {', '.join(updates)} WHERE match_id=%s", values)
        return jsonify({'message': 'Match updated.'})
    finally:
        conn.close()



@matches_bp.route('/<int:match_id>/squad', methods=['POST'])
@require_auth
def set_match_squad(match_id):
    """Body: { team_id, playing_xi: [player_id,...], extras: [player_id,...] }
    RELAXED: playing_xi can be ANY length >= 1 (used to require exactly 11)."""
    data = request.get_json() or {}
    team_id = data.get('team_id')
    playing_xi = data.get('playing_xi', [])
    extras = data.get('extras', [])

    if not isinstance(playing_xi, list) or not isinstance(extras, list):
        return jsonify({'error': 'Playing XI and substitute players must be lists.'}), 400
    if len(playing_xi) < 1:
        return jsonify({'error': 'At least 1 player must be selected to play.'}), 400

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                '''SELECT tournament_id, team1_id, team2_id, super_over_of_match_id
                   FROM matches WHERE match_id=%s''',
                (match_id,)
            )
            row = cur.fetchone()
        if not row:
            return jsonify({'error': 'Match not found.'}), 404
        if row['tournament_id'] and not assert_owns_tournament(conn, g.user['user_id'], row['tournament_id']):
            return jsonify({'error': 'Only the organizer of this tournament can do that.'}), 403
        if row['super_over_of_match_id']:
            if team_id not in (row['team1_id'], row['team2_id']):
                return jsonify({'error': 'Select a team that is playing in this Super Over.'}), 400
            with conn.cursor() as cur:
                cur.execute(
                    '''SELECT player_id FROM match_squad
                       WHERE match_id=%s AND team_id=%s AND is_playing_xi=TRUE''',
                    (row['super_over_of_match_id'], team_id)
                )
                eligible_player_ids = {player['player_id'] for player in cur.fetchall()}
            requested_player_ids = playing_xi + extras
            if (not eligible_player_ids
                    or any(not isinstance(player_id, int) or isinstance(player_id, bool)
                           for player_id in requested_player_ids)
                    or len(set(requested_player_ids)) != len(requested_player_ids)
                    or not set(requested_player_ids).issubset(eligible_player_ids)):
                return jsonify({
                    'error': "A Super Over can only include players from that team's playing XI in the tied match."
                }), 400

        rows = [(match_id, team_id, pid, True) for pid in playing_xi] + \
               [(match_id, team_id, pid, False) for pid in extras]
        try:
            conn.begin()
            with conn.cursor() as cur:
                cur.execute('DELETE FROM match_squad WHERE match_id=%s AND team_id=%s', (match_id, team_id))
                cur.executemany(
                    'INSERT INTO match_squad (match_id, team_id, player_id, is_playing_xi) VALUES (%s, %s, %s, %s)',
                    rows
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        return jsonify({'message': f'Squad saved for this match ({len(playing_xi)} playing).'}), 201
    finally:
        conn.close()


@matches_bp.route('/<int:match_id>/squad/<int:team_id>', methods=['GET'])
@require_auth
def get_match_squad(match_id, team_id):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                '''SELECT ms.is_playing_xi, p.player_id, p.full_name, p.player_role
                   FROM match_squad ms
                   JOIN player_profiles p ON p.player_id = ms.player_id
                   WHERE ms.match_id=%s AND ms.team_id=%s
                   ORDER BY ms.is_playing_xi DESC, p.full_name''',
                (match_id, team_id)
            )
            return jsonify(cur.fetchall())
    finally:
        conn.close()


def team_has_min_players(conn, match_id, team_id, minimum=1):
    """THE RELAXED-RULE CHECK: a team is eligible to play once it has at
    least `minimum` (default 1) players marked is_playing_xi for this match.
    Called before a match can be started (see scoring.py::start_innings)."""
    with conn.cursor() as cur:
        cur.execute(
            'SELECT COUNT(*) AS cnt FROM match_squad WHERE match_id=%s AND team_id=%s AND is_playing_xi=TRUE',
            (match_id, team_id)
        )
        return cur.fetchone()['cnt'] >= minimum


@matches_bp.route('/<int:match_id>/eligibility', methods=['GET'])
@require_auth
def check_eligibility(match_id):
    """Lets the frontend show 'ready to play' / 'needs players' per team
    before the organizer tries to start the match."""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT team1_id, team2_id FROM matches WHERE match_id=%s', (match_id,))
            match = cur.fetchone()
        if not match:
            return jsonify({'error': 'Match not found.'}), 404

        team1_ready = team_has_min_players(conn, match_id, match['team1_id'])
        team2_ready = team_has_min_players(conn, match_id, match['team2_id'])
        return jsonify({
            'team1_ready': team1_ready,
            'team2_ready': team2_ready,
            'can_start': team1_ready and team2_ready,
        })
    finally:
        conn.close()


# --- PLAYOFFS ---

@matches_bp.route('/generate-playoffs', methods=['POST'])
@require_auth
def generate_playoffs():
    data = request.get_json() or {}
    tournament_id = data.get('tournament_id')
    start_date = data.get('start_date')
    venue = data.get('venue')

    conn = get_connection()
    try:
        if not assert_owns_tournament(conn, g.user['user_id'], tournament_id):
            return jsonify({'error': 'Only the organizer of this tournament can do that.'}), 403

        with conn.cursor() as cur:
            cur.execute('SELECT * FROM tournaments WHERE tournament_id=%s', (tournament_id,))
            tournament = cur.fetchone()
            cur.execute(
                '''SELECT team_id FROM points_table WHERE tournament_id=%s
                   ORDER BY points DESC, net_run_rate DESC''',
                (tournament_id,)
            )
            standings = cur.fetchall()

        if not tournament['playoff_format']:
            return jsonify({'error': 'Set a playoff format first (top2 / top3 / top4).'}), 400

        date = datetime.strptime(start_date, '%Y-%m-%d')
        fixtures = []

        if tournament['playoff_format'] == 'top2_final_only':
            fixtures.append(('final', standings[0]['team_id'], standings[1]['team_id'], date))
        elif tournament['playoff_format'] == 'top3_one_semi':
            fixtures.append(('semifinal', standings[1]['team_id'], standings[2]['team_id'], date))
        elif tournament['playoff_format'] == 'top4_two_semis':
            fixtures.append(('semifinal', standings[0]['team_id'], standings[3]['team_id'], date))
            fixtures.append(('semifinal', standings[1]['team_id'], standings[2]['team_id'], date + timedelta(days=2)))

        with conn.cursor() as cur:
            for match_type, team1, team2, match_date in fixtures:
                cur.execute(
                    '''INSERT INTO matches (tournament_id, match_type, team1_id, team2_id, overs, ball_type, venue, match_datetime)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s)''',
                    (tournament_id, match_type, team1, team2, tournament['overs_per_match'],
                     tournament['ball_type'], venue, match_date)
                )
            cur.execute("UPDATE tournaments SET status='playoffs' WHERE tournament_id=%s", (tournament_id,))

        return jsonify({'message': 'Playoff fixtures generated.', 'top_of_table': standings}), 201
    finally:
        conn.close()