import os
from decimal import Decimal

basedir = os.path.abspath(os.path.dirname(__file__))


class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY') or 'charging-station-secret-key-2024'
    SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL') or \
        'sqlite:///' + os.path.join(basedir, 'charging_station.db')
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    FLASK_APP = 'run.py'
    FLASK_DEBUG = True
    
    WTF_CSRF_ENABLED = False
    
    # 充电桩配置
    CHARGING_RATE_PER_HOUR = Decimal('2.0')  # 每小时充电费用
    OVERTIME_FEE_PER_HOUR = Decimal('5.0')   # 超时占用费每小时
    RESERVATION_MAX_HOURS = 24     # 最大预约时长
    RESERVATION_MIN_HOURS = 1      # 最小预约时长
    
    # 金额配置
    MAX_RECHARGE_AMOUNT = Decimal('10000.00')
    MIN_RECHARGE_AMOUNT = Decimal('0.01')
    MAX_BALANCE = Decimal('100000.00')
    
    # 二维码配置
    QR_CODE_SIZE = 200
    
    # 登录安全配置
    LOGIN_MAX_ATTEMPTS = 5
    LOGIN_LOCKOUT_MINUTES = 30
