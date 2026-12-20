import pymysql
import pymysql.cursors
import os
from dotenv import load_dotenv

load_dotenv()


def get_connection():
    
    return pymysql.connect(
        host=os.getenv('DB_HOST', 'localhost'),
        user=os.getenv('DB_USER', 'root'),
        password=os.getenv('DB_PASSWORD', 'Hemanth@18'),
        database=os.getenv('DB_NAME', 'crickpro_db'),
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=True,
    )