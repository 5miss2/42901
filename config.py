import os
from decimal import Decimal
from datetime import timedelta

basedir = os.path.abspath(os.path.dirname(__file__))


class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY') or 'charging-station-secret-key-2024'
    SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL') or \
        'sqlite:///' + os.path.join(basedir, 'charging_station.db')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    FLASK_APP = 'run.py'
    FLASK_DEBUG = True
    
    WTF_CSRF_ENABLED = False
    
    CHARGING_RATE_PER_HOUR = Decimal('2.0')
    OVERTIME_FEE_PER_HOUR = Decimal('5.0')
    RESERVATION_MAX_HOURS = 24
    RESERVATION_MIN_HOURS = 1
    
    FREE_OVERTIME_MINUTES = 15
    OVERTIME_MIN_CHARGE = Decimal('2.0')
    OVERTIME_CHARGE_UNIT_MINUTES = 30
    
    CANCELLATION_FREE_MINUTES = 60
    CANCELLATION_FEE_RATE = Decimal('0.2')
    CANCELLATION_FEE_MIN = Decimal('1.0')
    CANCELLATION_FEE_MAX = Decimal('50.0')
    
    MAX_RECHARGE_AMOUNT = Decimal('10000.00')
    MIN_RECHARGE_AMOUNT = Decimal('0.01')
    MAX_BALANCE = Decimal('100000.00')
    
    QR_CODE_SIZE = 200
    
    LOGIN_MAX_ATTEMPTS = 5
    LOGIN_LOCKOUT_MINUTES = 30
