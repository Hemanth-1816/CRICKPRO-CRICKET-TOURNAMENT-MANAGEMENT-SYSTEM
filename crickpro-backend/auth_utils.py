import os
import jwt
from functools import wraps
from flask import request, jsonify, g
from dotenv import load_dotenv

load_dotenv()
JWT_SECRET = os.getenv('JWT_SECRET', 'super_secret_crickpro_key_2026_xyz987')


def require_auth(fn):
    
    @wraps(fn)
    def wrapper(*args, **kwargs):
        header = request.headers.get('Authorization', '')
        token = header[7:] if header.startswith('Bearer ') else None
        if not token:
            return jsonify({'error': 'Not logged in. Please sign in again.'}), 401
        try:
            payload = jwt.decode(token, JWT_SECRET, algorithms=['HS256'])
            g.user = payload  
        except jwt.PyJWTError:
            return jsonify({'error': 'Session expired. Please sign in again.'}), 401
        return fn(*args, **kwargs)
    return wrapper


def sign_token(user_id, username):
    return jwt.encode({'user_id': user_id, 'username': username}, JWT_SECRET, algorithm='HS256')