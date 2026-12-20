from flask import Blueprint, request, jsonify, g
from db import get_connection
from auth_utils import require_auth
from routes.tournament import assert_owns_tournament

teams_bp = Blueprint('teams', __name__)


@teams_bp.route('', methods=['GET'])
@require_auth
def list_all_teams():
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                '''SELECT tm.team_id, tm.team_name, tm.tournament_id, t.name AS tournament_name
                   FROM teams tm LEFT JOIN tournaments t ON t.tournament_id=tm.tournament_id
                   ORDER BY t.name, tm.team_name'''
            )
            return jsonify(cur.fetchall())
    finally:
        conn.close()


@teams_bp.route('', methods=['POST'])
@require_auth
def register_team():
    data = request.get_json() or {}
    tournament_id = data.get('tournament_id')
    team_name = data.get('team_name')

    if not isinstance(tournament_id, int) or isinstance(tournament_id, bool) or tournament_id < 1:
        return jsonify({'error': 'A valid tournament ID is required. Open the tournament from My Tournaments and try again.'}), 400
    if not isinstance(team_name, str) or not team_name.strip():
        return jsonify({'error': 'Team name is required.'}), 400
    team_name = team_name.strip()

    conn = get_connection()
    try:
        if not assert_owns_tournament(conn, g.user['user_id'], tournament_id):
            return jsonify({'error': 'Only the organizer of this tournament can do that.'}), 403
        with conn.cursor() as cur:
            cur.execute('SELECT num_teams FROM tournaments WHERE tournament_id=%s', (tournament_id,))
            tournament = cur.fetchone()
            cur.execute('SELECT COUNT(*) AS team_count FROM teams WHERE tournament_id=%s', (tournament_id,))
            team_count = cur.fetchone()['team_count']
            if team_count >= tournament['num_teams']:
                return jsonify({'error': f'This tournament is full ({tournament["num_teams"]} teams maximum). Increase the team limit or remove a team first.'}), 409
            try:
                cur.execute(
                    'INSERT INTO teams (tournament_id, team_name) VALUES (%s, %s)',
                    (tournament_id, team_name)
                )
            except Exception as e:
                if 'Duplicate' in str(e):
                    return jsonify({'error': 'A team with that name already exists in this tournament.'}), 409
                raise
            return jsonify({'team_id': cur.lastrowid}), 201
    finally:
        conn.close()


@teams_bp.route('/<int:team_id>', methods=['DELETE'])
@require_auth
def delete_team(team_id):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT tournament_id FROM teams WHERE team_id=%s', (team_id,))
            team = cur.fetchone()
        if not team:
            return jsonify({'error': 'Team not found.'}), 404
        if not assert_owns_tournament(conn, g.user['user_id'], team['tournament_id']):
            return jsonify({'error': 'Only the organizer of this tournament can do that.'}), 403

        with conn.cursor() as cur:
            cur.execute(
                'SELECT COUNT(*) AS match_count FROM matches WHERE team1_id=%s OR team2_id=%s',
                (team_id, team_id)
            )
            if cur.fetchone()['match_count']:
                return jsonify({'error': 'This team is already in a scheduled match and cannot be removed.'}), 409
            cur.execute('DELETE FROM points_table WHERE team_id=%s', (team_id,))
            cur.execute('DELETE FROM teams WHERE team_id=%s', (team_id,))
        return jsonify({'message': 'Team removed.'})
    finally:
        conn.close()


@teams_bp.route('/<int:team_id>', methods=['PATCH'])
@require_auth
def rename_team(team_id):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT tournament_id FROM teams WHERE team_id=%s', (team_id,))
            row = cur.fetchone()
        if not row or not assert_owns_tournament(conn, g.user['user_id'], row['tournament_id']):
            return jsonify({'error': 'Only the organizer of this tournament can do that.'}), 403

        team_name = (request.get_json() or {}).get('team_name')
        with conn.cursor() as cur:
            cur.execute('UPDATE teams SET team_name=%s WHERE team_id=%s', (team_name, team_id))
        return jsonify({'message': 'Team updated.'})
    finally:
        conn.close()


@teams_bp.route('/tournament/<int:tournament_id>', methods=['GET'])
@require_auth
def list_teams(tournament_id):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT * FROM teams WHERE tournament_id=%s ORDER BY team_name', (tournament_id,))
            return jsonify(cur.fetchall())
    finally:
        conn.close()




@teams_bp.route('/<int:team_id>/squad', methods=['POST'])
@require_auth
def add_to_squad(team_id):
    data = request.get_json() or {}
    player_username = data.get('player_username')
    tournament_id = data.get('tournament_id')
    jersey_no = data.get('jersey_no')

    conn = get_connection()
    try:
        if not assert_owns_tournament(conn, g.user['user_id'], tournament_id):
            return jsonify({'error': 'Only the organizer of this tournament can do that.'}), 403

        with conn.cursor() as cur:
            cur.execute(
                '''SELECT p.player_id FROM player_profiles p
                   JOIN users u ON u.user_id = p.user_id
                   WHERE u.username=%s''',
                (player_username,)
            )
            player = cur.fetchone()
        if not player:
            return jsonify({'error': 'No player found with that username.'}), 404

        with conn.cursor() as cur:
            try:
                cur.execute(
                    'INSERT INTO squads (team_id, player_id, tournament_id, jersey_no) VALUES (%s, %s, %s, %s)',
                    (team_id, player['player_id'], tournament_id, jersey_no)
                )
            except Exception as e:
                if 'Duplicate' in str(e):
                    return jsonify({'error': 'That player is already in this squad.'}), 409
                raise
        return jsonify({'message': f'{player_username} added to squad.'}), 201
    finally:
        conn.close()


@teams_bp.route('/<int:team_id>/squad/<int:player_id>', methods=['DELETE'])
@require_auth
def remove_from_squad(team_id, player_id):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT tournament_id FROM teams WHERE team_id=%s', (team_id,))
            row = cur.fetchone()
        if not row or not assert_owns_tournament(conn, g.user['user_id'], row['tournament_id']):
            return jsonify({'error': 'Only the organizer of this tournament can do that.'}), 403

        with conn.cursor() as cur:
            cur.execute('DELETE FROM squads WHERE team_id=%s AND player_id=%s', (team_id, player_id))
        return jsonify({'message': 'Player removed from squad.'})
    finally:
        conn.close()


@teams_bp.route('/<int:team_id>/squad', methods=['GET'])
@require_auth
def get_squad(team_id):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                '''SELECT s.jersey_no, p.player_id, p.full_name, p.player_role, u.username
                   FROM squads s
                   JOIN player_profiles p ON p.player_id = s.player_id
                   JOIN users u ON u.user_id = p.user_id
                   WHERE s.team_id=%s ORDER BY p.full_name''',
                (team_id,)
            )
            return jsonify(cur.fetchall())
    finally:
        conn.close()


@teams_bp.route('/search-players/<query>', methods=['GET'])
@require_auth
def search_players(query):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                '''SELECT p.player_id, p.full_name, u.username FROM player_profiles p
                   JOIN users u ON u.user_id = p.user_id
                   WHERE u.username LIKE %s LIMIT 10''',
                (f'%{query}%',)
            )
            return jsonify(cur.fetchall())
    finally:
        conn.close()