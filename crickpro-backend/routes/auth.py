import bcrypt
import random
import string
from datetime import datetime, timedelta
from flask import Blueprint, request, jsonify, g

from db import get_connection
from auth_utils import require_auth, sign_token

auth_bp = Blueprint('auth', __name__)


@auth_bp.route('/signup', methods=['POST'])
def signup():
    
    data = request.get_json() or {}
    username = data.get('username')
    email = data.get('email')
    password = data.get('password')
    full_name = data.get('full_name')

    if not all([username, email, password, full_name]):
        return jsonify({'error': 'Username, full name, email and password are all required.'}), 400

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT user_id FROM users WHERE username=%s OR email=%s', (username, email))
            if cur.fetchone():
                return jsonify({'error': 'That username or email is already taken.'}), 409

            password_hash = bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()
            cur.execute(
                'INSERT INTO users (username, email, password_hash) VALUES (%s, %s, %s)',
                (username, email, password_hash)
            )
            user_id = cur.lastrowid

            cur.execute(
                'INSERT INTO player_profiles (user_id, full_name) VALUES (%s, %s)',
                (user_id, full_name)
            )

        token = sign_token(user_id, username)
        return jsonify({'token': token, 'user': {'user_id': user_id, 'username': username}}), 201
    finally:
        conn.close()


@auth_bp.route('/login', methods=['POST'])
def login():
    data = request.get_json() or {}
    identifier = data.get('emailOrUsername')
    password = data.get('password')

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT * FROM users WHERE email=%s OR username=%s', (identifier, identifier))
            user = cur.fetchone()
        if not user:
            return jsonify({'error': 'No account found with that email/username.'}), 401
        if not bcrypt.checkpw(password.encode(), user['password_hash'].encode()):
            return jsonify({'error': 'Incorrect password.'}), 401

        
        with conn.cursor() as cur:
            cur.execute('SELECT admin_id FROM admins WHERE user_id=%s', (user['user_id'],))
            admin_row = cur.fetchone()

        token = sign_token(user['user_id'], user['username'])
        return jsonify({
            'token': token,
            'user': {
                'user_id': user['user_id'],
                'username': user['username'],
                'is_admin': bool(admin_row),
            }
        })
    finally:
        conn.close()


@auth_bp.route('/forgot-password', methods=['POST'])
def forgot_password():
    email = (request.get_json() or {}).get('email')
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT user_id FROM users WHERE email=%s', (email,))
            if not cur.fetchone():
                return jsonify({'message': 'If that email exists, a reset code has been sent.'})

            code = ''.join(random.choices(string.digits, k=6))
            expires = datetime.now() + timedelta(minutes=15)
            cur.execute(
                'UPDATE users SET reset_code=%s, reset_code_expires_at=%s WHERE email=%s',
                (code, expires, email)
            )
        print(f"[PASSWORD RESET] Code for {email}: {code}")  # swap for real email later
        return jsonify({'message': 'If that email exists, a reset code has been sent.'})
    finally:
        conn.close()


@auth_bp.route('/reset-password', methods=['POST'])
def reset_password():
    data = request.get_json() or {}
    email, code, new_password = data.get('email'), data.get('code'), data.get('newPassword')

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT user_id, reset_code, reset_code_expires_at FROM users WHERE email=%s', (email,))
            user = cur.fetchone()
        if not user or user['reset_code'] != code:
            return jsonify({'error': 'Incorrect reset code.'}), 400
        if user['reset_code_expires_at'] < datetime.now():
            return jsonify({'error': 'Reset code expired. Request a new one.'}), 400

        password_hash = bcrypt.hashpw(new_password.encode(), bcrypt.gensalt()).decode()
        with conn.cursor() as cur:
            cur.execute(
                'UPDATE users SET password_hash=%s, reset_code=NULL, reset_code_expires_at=NULL WHERE user_id=%s',
                (password_hash, user['user_id'])
            )
        return jsonify({'message': 'Password updated. You can log in now.'})
    finally:
        conn.close()


@auth_bp.route('/username', methods=['PATCH'])
@require_auth
def change_username():
    new_username = (request.get_json() or {}).get('newUsername')
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute('SELECT user_id FROM users WHERE username=%s', (new_username,))
            if cur.fetchone():
                return jsonify({'error': 'That username is taken.'}), 409
            cur.execute('UPDATE users SET username=%s WHERE user_id=%s', (new_username, g.user['user_id']))
        return jsonify({'message': 'Username updated.'})
    finally:
        conn.close()