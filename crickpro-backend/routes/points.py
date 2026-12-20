from flask import Blueprint, jsonify
from db import get_connection
from auth_utils import require_auth

points_bp = Blueprint('points', __name__)


@points_bp.route('/tournament/<int:tournament_id>', methods=['GET'])
@require_auth
def points_table(tournament_id):
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                '''SELECT pt.*, t.team_name
                   FROM points_table pt JOIN teams t ON t.team_id = pt.team_id
                   WHERE pt.tournament_id=%s
                   ORDER BY pt.points DESC, pt.net_run_rate DESC''',
                (tournament_id,)
            )
            return jsonify(cur.fetchall())
    finally:
        conn.close()