import re
from decimal import Decimal
from time import perf_counter

import pymysql
from flask import Blueprint, jsonify, request

from auth_utils import require_auth
from db import get_connection

reports_bp = Blueprint('reports', __name__)

ALLOWED_TABLES = {
    'users',
    'deliveries',
    'innings',
    'match_squad',
    'matches',
    'player_profiles',
    'player_skills',
    'points_table',
    'squads',
    'teams',
    'tournaments',
    'v_batting_stats',
    'v_bowling_stats',
    'v_fielding_stats',
}
BLOCKED_WORDS = re.compile(
    r'\b(?:ALTER|ANALYZE|CALL|CREATE|DELETE|DO|DROP|GRANT|INSERT|INTO|'
    r'LOAD_FILE|LOCK|OUTFILE|RENAME|REPLACE|REVOKE|SLEEP|BENCHMARK|'
    r'TRUNCATE|UNLOCK|UPDATE|USE|GET_LOCK|RELEASE_LOCK|'
    r'INFORMATION_SCHEMA|PERFORMANCE_SCHEMA|RESET_CODE|PASSWORD_HASH|'
    r'CONTACT_NUM)\b',
    re.IGNORECASE,
)
TABLE_REFERENCE = re.compile(r'\b(?:FROM|JOIN)\s+([A-Za-z_][A-Za-z0-9_.]*)', re.IGNORECASE)
CTE_NAME = re.compile(r'(?:\bWITH\b|,)\s*([A-Za-z_][A-Za-z0-9_]*)\s+AS\s*\(', re.IGNORECASE)
STRING_LITERAL = re.compile(r"'(?:''|\\.|[^'])*'")
FROM_CLAUSE_TOKEN = re.compile(
    r'\(|\)|,|\bFROM\b|\b(?:WHERE|GROUP\s+BY|ORDER\s+BY|HAVING|LIMIT|UNION)\b',
    re.IGNORECASE,
)
TOP_LEVEL_TOKEN = re.compile(r"'(?:''|\\.|[^'])*'|[()]|\b([A-Za-z_][A-Za-z0-9_]*)\b")
MAX_QUERY_LENGTH = 10_000
MAX_RESULT_ROWS = 100


def has_comma_join(statement):
    depth = 0
    from_depths = set()
    for token in FROM_CLAUSE_TOKEN.finditer(statement):
        value = token.group(0).upper()
        if value == '(':
            depth += 1
        elif value == ')':
            from_depths.discard(depth)
            depth -= 1
        elif value == 'FROM':
            from_depths.add(depth)
        elif value == ',' and depth in from_depths:
            return True
        elif value in {'WHERE', 'GROUP BY', 'ORDER BY', 'HAVING', 'LIMIT', 'UNION'}:
            from_depths.discard(depth)
    return False


def has_top_level_limit(statement):
    depth = 0
    for token in TOP_LEVEL_TOKEN.finditer(statement):
        value = token.group(0)
        if value.startswith("'"):
            continue
        if value == '(':
            depth += 1
        elif value == ')':
            depth -= 1
        elif depth == 0 and token.group(1) and token.group(1).upper() == 'LIMIT':
            return True
    return False


def validate_read_query(query):
    if not isinstance(query, str) or not query.strip():
        return 'Enter a SQL query to run.'
    if len(query) > MAX_QUERY_LENGTH:
        return f'Queries must be {MAX_QUERY_LENGTH:,} characters or fewer.'
    if '--' in query or '/*' in query or '#' in query:
        return 'SQL comments are not supported in report queries.'

    statement = query.strip()
    if statement.endswith(';'):
        statement = statement[:-1].rstrip()
    if ';' in statement:
        return 'Run one SQL query at a time.'

    normalized = STRING_LITERAL.sub("''", statement).replace('`', '')
    if not re.match(r'^(?:SELECT|WITH)\b', normalized, re.IGNORECASE):
        return 'Only read-only SELECT queries are allowed.'
    if BLOCKED_WORDS.search(normalized):
        return 'This query contains a restricted operation or field.'
    if has_comma_join(normalized):
        return 'Use explicit JOIN syntax instead of comma-separated tables.'

    cte_names = {name.lower() for name in CTE_NAME.findall(normalized)}
    references = TABLE_REFERENCE.findall(normalized)
    for reference in references:
        if '.' in reference or reference.lower() not in ALLOWED_TABLES | cte_names:
            return f'The table "{reference}" is not available in SQL Reports.'
    return None


def json_value(value):
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if hasattr(value, 'isoformat'):
        return value.isoformat()
    return value


@reports_bp.route('/query', methods=['POST'])
@require_auth
def run_query():
    data = request.get_json(silent=True) or {}
    query = data.get('query')
    error = validate_read_query(query)
    if error:
        return jsonify({'error': error}), 400

    statement = query.strip().rstrip(';').strip()
    if not has_top_level_limit(statement):
        statement = f'{statement} LIMIT {MAX_RESULT_ROWS + 1}'
    conn = get_connection()
    started_at = perf_counter()
    try:
        with conn.cursor() as cur:
            cur.execute('SET SESSION MAX_EXECUTION_TIME=5000')
            cur.execute('START TRANSACTION READ ONLY')
            result_cursor = conn.cursor(pymysql.cursors.SSCursor)
            try:
                result_cursor.execute(statement)
                columns = [column[0] for column in result_cursor.description or ()]
                rows = result_cursor.fetchmany(MAX_RESULT_ROWS + 1)
                truncated = len(rows) > MAX_RESULT_ROWS
                rows = rows[:MAX_RESULT_ROWS]
            finally:
                result_cursor.close()
        conn.rollback()
        return jsonify({
            'query': statement,
            'columns': columns,
            'rows': [[json_value(value) for value in row] for row in rows],
            'row_count': len(rows),
            'truncated': truncated,
            'elapsed_ms': round((perf_counter() - started_at) * 1000),
        })
    except pymysql.MySQLError as exc:
        conn.rollback()
        detail = exc.args[1] if len(exc.args) > 1 else 'the query could not be executed'
        return jsonify({'error': f'Database rejected the query: {detail}'}), 400
    finally:
        conn.close()


@reports_bp.route('/schema', methods=['GET'])
@require_auth
def list_report_objects():
    return jsonify({
        'tables': sorted(ALLOWED_TABLES - {
            'v_batting_stats', 'v_bowling_stats', 'v_fielding_stats',
        }),
        'views': sorted({
            'v_batting_stats', 'v_bowling_stats', 'v_fielding_stats',
        }),
    })
