from flask import Flask, jsonify
from flask_cors import CORS

from routes.auth import auth_bp
from routes.tournament import tournaments_bp
from routes.teams import teams_bp
from routes.matches import matches_bp
from routes.scoring import scoring_bp
from routes.points import points_bp
from routes.players import players_bp
from routes.reports import reports_bp

app = Flask(__name__)
CORS(app)

app.register_blueprint(auth_bp, url_prefix='/api/auth')
app.register_blueprint(tournaments_bp, url_prefix='/api/tournaments')
app.register_blueprint(teams_bp, url_prefix='/api/teams')
app.register_blueprint(matches_bp, url_prefix='/api/matches')
app.register_blueprint(scoring_bp, url_prefix='/api/scoring')
app.register_blueprint(points_bp, url_prefix='/api/points')
app.register_blueprint(players_bp, url_prefix='/api/players')
app.register_blueprint(reports_bp, url_prefix='/api/reports')


@app.route('/api/health')
def health():
    return jsonify({'status': 'ok'})


if __name__ == '__main__':
    app.run(debug=True, port=5000)