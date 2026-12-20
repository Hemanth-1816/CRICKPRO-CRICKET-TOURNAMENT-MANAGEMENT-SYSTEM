from flask import Blueprint, request, jsonify, g
from db import get_connection
from auth_utils import require_auth

tournaments_bp = Blueprint('tournaments', __name__)


def get_or_create_admin(conn, user_id):
   
    with conn.cursor() as cur:
        cur.execute('SELECT admin_id FROM admins WHERE user_id=%s', (user_id,))
        row = cur.fetchone()
        if row:
            return row['admin_id']

        cur.execute('SELECT username, email FROM users WHERE user_id=%s', (user_id,))
        user = cur.fetchone()
        cur.execute(
            'INSERT INTO admins (user_id, admin_name, email) VALUES (%s, %s, %s)',
            (user_id, user['username'], user['email'])
        )
        return cur.lastrowid


def assert_owns_tournament(conn, user_id, tournament_id):
    
    with conn.cursor() as cur:
        cur.execute(
            '''SELECT t.tournament_id FROM tournaments t
               JOIN admins a ON a.admin_id = t.admin_id
               WHERE t.tournament_id=%s AND a.user_id=%s''',
            (tournament_id, user_id)
        )
        return cur.fetchone() is not None


@tournaments_bp.route('/host', methods=['POST'])
@require_auth
def host_tournament():
    
    data = request.get_json() or {}
    name = data.get('name')
    num_teams = data.get('num_teams')
    overs_per_match = data.get('overs_per_match')
    ball_type = data.get('ball_type')

    if not all([name, num_teams, overs_per_match, ball_type]):
        return jsonify({'error': 'Tournament name, number of teams, overs and ball type are all required.'}), 400

    conn = get_connection()
    try:
        admin_id = get_or_create_admin(conn, g.user['user_id'])
        with conn.cursor() as cur:
            cur.execute(
                '''INSERT INTO tournaments (name, num_teams, overs_per_match, ball_type, admin_id)
                   VALUES (%s, %s, %s, %s, %s)''',
                (name, num_teams, overs_per_match, ball_type, admin_id)
            )
            tournament_id = cur.lastrowid
        return jsonify({'tournament_id': tournament_id, 'admin_id': admin_id}), 201
    finally:
        conn.close()


@tournaments_bp.route('', methods=['GET'])
@require_auth
def list_tournaments():
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                '''SELECT t.*, COUNT(tm.team_id) AS teams_registered,
                          (SELECT COALESCE(
                              (SELECT super_winner.team_name
                               FROM matches so
                               JOIN teams super_winner ON super_winner.team_id=so.winner_team_id
                               WHERE so.super_over_of_match_id=final.match_id
                                 AND so.status='completed' AND so.winner_team_id IS NOT NULL
                               ORDER BY so.super_over_number DESC LIMIT 1),
                              final_winner.team_name)
                           FROM matches final
                           LEFT JOIN teams final_winner ON final_winner.team_id=final.winner_team_id
                           WHERE final.tournament_id=t.tournament_id
                             AND final.match_type='final' AND final.status='completed'
                           ORDER BY final.match_datetime DESC LIMIT 1) AS winner_name
                   FROM tournaments t
                   LEFT JOIN teams tm ON tm.tournament_id = t.tournament_id
                   GROUP BY t.tournament_id
                   ORDER BY t.created_at DESC'''
            )
            return jsonify(cur.fetchall())
    finally:
        conn.close()


@tournaments_bp.route('/mine', methods=['GET'])
@require_auth
def my_tournaments():
    """Tournaments THIS user organizes (their admin dashboard list)."""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                '''SELECT t.* FROM tournaments t
                   JOIN admins a ON a.admin_id = t.admin_id
                   WHERE a.user_id = %s
                   ORDER BY t.created_at DESC''',
                (g.user['user_id'],)
            )
            return jsonify(cur.fetchall())
    finally:
        conn.close()


@tournaments_bp.route('/<int:tournament_id>', methods=['GET'])
@require_auth
def get_tournament(tournament_id):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT * FROM tournaments WHERE tournament_id=%s', (tournament_id,))
            row = cur.fetchone()
        if not row:
            return jsonify({'error': 'Tournament not found.'}), 404
        with conn.cursor() as cur:
            cur.execute(
                '''SELECT COALESCE(
                           (SELECT super_winner.team_name
                            FROM matches so
                            JOIN teams super_winner ON super_winner.team_id=so.winner_team_id
                            WHERE so.super_over_of_match_id=final.match_id
                              AND so.status='completed' AND so.winner_team_id IS NOT NULL
                            ORDER BY so.super_over_number DESC LIMIT 1),
                           final_winner.team_name) AS winner_name
                   FROM matches final
                   LEFT JOIN teams final_winner ON final_winner.team_id=final.winner_team_id
                   WHERE final.tournament_id=%s
                     AND final.match_type='final' AND final.status='completed'
                   ORDER BY final.match_datetime DESC LIMIT 1''',
                (tournament_id,)
            )
            final_result = cur.fetchone()
        row['winner_name'] = final_result['winner_name'] if final_result else None
        row['is_owner'] = assert_owns_tournament(conn, g.user['user_id'], tournament_id)
        return jsonify(row)
    finally:
        conn.close()


@tournaments_bp.route('/<int:tournament_id>/team-limit', methods=['PATCH'])
@require_auth
def update_team_limit(tournament_id):
    data = request.get_json() or {}
    team_limit = data.get('num_teams')
    if not isinstance(team_limit, int) or isinstance(team_limit, bool) or team_limit < 1:
        return jsonify({'error': 'Team limit must be a positive whole number.'}), 400

    conn = get_connection()
    try:
        if not assert_owns_tournament(conn, g.user['user_id'], tournament_id):
            return jsonify({'error': 'Only the organizer of this tournament can do that.'}), 403
        with conn.cursor() as cur:
            cur.execute('SELECT COUNT(*) AS team_count FROM teams WHERE tournament_id=%s', (tournament_id,))
            team_count = cur.fetchone()['team_count']
            if team_limit < team_count:
                return jsonify({'error': f'Team limit cannot be lower than the {team_count} teams already registered.'}), 400
            cur.execute('UPDATE tournaments SET num_teams=%s WHERE tournament_id=%s', (team_limit, tournament_id))
        return jsonify({'message': 'Team limit updated.', 'num_teams': team_limit})
    finally:
        conn.close()


@tournaments_bp.route('/<int:tournament_id>/status', methods=['PATCH'])
@require_auth
def update_status(tournament_id):
    conn = get_connection()
    try:
        if not assert_owns_tournament(conn, g.user['user_id'], tournament_id):
            return jsonify({'error': 'Only the organizer of this tournament can do that.'}), 403
        status = (request.get_json() or {}).get('status')
        with conn.cursor() as cur:
            cur.execute('UPDATE tournaments SET status=%s WHERE tournament_id=%s', (status, tournament_id))
        return jsonify({'message': f'Tournament marked as {status}.'})
    finally:
        conn.close()


@tournaments_bp.route('/<int:tournament_id>/playoff-format', methods=['PATCH'])
@require_auth
def set_playoff_format(tournament_id):
    conn = get_connection()
    try:
        if not assert_owns_tournament(conn, g.user['user_id'], tournament_id):
            return jsonify({'error': 'Only the organizer of this tournament can do that.'}), 403
        fmt = (request.get_json() or {}).get('playoff_format')
        allowed = ['top2_final_only', 'top3_one_semi', 'top4_two_semis']
        if fmt not in allowed:
            return jsonify({'error': 'Invalid playoff format.'}), 400
        with conn.cursor() as cur:
            cur.execute('UPDATE tournaments SET playoff_format=%s WHERE tournament_id=%s', (fmt, tournament_id))
        return jsonify({'message': 'Playoff format saved.'})
    finally:
        conn.close()