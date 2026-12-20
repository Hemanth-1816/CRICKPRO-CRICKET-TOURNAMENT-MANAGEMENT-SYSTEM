from flask import Blueprint, jsonify, g, request
from db import get_connection
from auth_utils import require_auth

players_bp = Blueprint('players', __name__)


@players_bp.route('/me/skills', methods=['PUT'])
@require_auth
def update_my_skills():
    data = request.get_json() or {}
    skills = data.get('skills')
    if not isinstance(skills, list) or any(not isinstance(skill, str) for skill in skills):
        return jsonify({'error': 'Skills must be provided as a list of text values.'}), 400

    normalized_skills = []
    seen_skills = set()
    for skill in skills:
        skill = skill.strip()
        if not skill:
            continue
        if len(skill) > 40:
            return jsonify({'error': 'Each skill must be 40 characters or fewer.'}), 400
        normalized = skill.casefold()
        if normalized not in seen_skills:
            normalized_skills.append(skill)
            seen_skills.add(normalized)
    if len(normalized_skills) > 20:
        return jsonify({'error': 'You can add up to 20 skills.'}), 400

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT player_id FROM player_profiles WHERE user_id=%s', (g.user['user_id'],))
            profile = cur.fetchone()
            if not profile:
                return jsonify({'error': 'Player profile not found.'}), 404
            conn.begin()
            cur.execute('DELETE FROM player_skills WHERE player_id=%s', (profile['player_id'],))
            if normalized_skills:
                cur.executemany(
                    'INSERT INTO player_skills (player_id, skill) VALUES (%s, %s)',
                    [(profile['player_id'], skill) for skill in normalized_skills]
                )
            conn.commit()
        return jsonify({'skills': normalized_skills, 'message': 'Skills updated.'})
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


@players_bp.route('/me', methods=['GET'])
@require_auth
def my_dashboard():
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT * FROM player_profiles WHERE user_id=%s', (g.user['user_id'],))
            profile = cur.fetchone()
        if not profile:
            return jsonify({'error': 'Player profile not found.'}), 404

        with conn.cursor() as cur:
            cur.execute('SELECT * FROM v_batting_stats WHERE player_id=%s', (profile['player_id'],))
            batting = cur.fetchone() or {}
            cur.execute('SELECT * FROM v_bowling_stats WHERE player_id=%s', (profile['player_id'],))
            bowling = cur.fetchone() or {}
            cur.execute('SELECT * FROM v_fielding_stats WHERE player_id=%s', (profile['player_id'],))
            fielding = cur.fetchone() or {}
            cur.execute('SELECT skill FROM player_skills WHERE player_id=%s', (profile['player_id'],))
            skills = [r['skill'] for r in cur.fetchall()]

            cur.execute(
                  '''SELECT DISTINCT m.match_id, m.match_datetime, m.match_type, m.result_note,
                         pom.full_name AS player_of_match_name,
                         t1.team_name AS team1_name, t2.team_name AS team2_name
                   FROM match_squad ms
                   JOIN matches m ON m.match_id = ms.match_id
                   JOIN teams t1 ON t1.team_id = m.team1_id
                   JOIN teams t2 ON t2.team_id = m.team2_id
                     LEFT JOIN player_profiles pom ON pom.player_id = m.player_of_match_id
                   WHERE ms.player_id=%s AND m.status='completed'
                   ORDER BY m.match_datetime DESC''',
                (profile['player_id'],)
            )
            matches = cur.fetchall()

        highlights = [m for m in matches if m['match_type'] != 'league'][:5]

        return jsonify({
            'profile': profile,
            'skills': skills,
            'batting': batting,
            'bowling': bowling,
            'fielding': fielding,
            'matches': matches,
            'highlights': highlights,
        })
    finally:
        conn.close()


@players_bp.route('/<int:player_id>', methods=['GET'])
@require_auth
def public_profile(player_id):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT * FROM player_profiles WHERE player_id=%s', (player_id,))
            profile = cur.fetchone()
        if not profile:
            return jsonify({'error': 'Player not found.'}), 404

        with conn.cursor() as cur:
            cur.execute('SELECT * FROM v_batting_stats WHERE player_id=%s', (player_id,))
            batting = cur.fetchone() or {}
            cur.execute('SELECT * FROM v_bowling_stats WHERE player_id=%s', (player_id,))
            bowling = cur.fetchone() or {}
            cur.execute('SELECT * FROM v_fielding_stats WHERE player_id=%s', (player_id,))
            fielding = cur.fetchone() or {}
            cur.execute('SELECT skill FROM player_skills WHERE player_id=%s', (player_id,))
            skills = [r['skill'] for r in cur.fetchall()]

        return jsonify({'profile': profile, 'skills': skills, 'batting': batting, 'bowling': bowling, 'fielding': fielding})
    finally:
        conn.close()