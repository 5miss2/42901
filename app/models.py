from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import UserMixin
from app import db, login_manager


def get_current_utc_time():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def safe_decimal(value):
    if value is None:
        return Decimal('0.00')
    try:
        return Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    except (ValueError, TypeError):
        return Decimal('0.00')


def decimal_to_float(value):
    if value is None:
        return 0.0
    try:
        return float(value)
    except (ValueError, TypeError):
        return 0.0


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(256))
    real_name = db.Column(db.String(80))
    phone = db.Column(db.String(20))
    balance = db.Column(db.Float, default=0.0)
    is_admin = db.Column(db.Boolean, default=False)
    login_attempts = db.Column(db.Integer, default=0)
    locked_until = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=get_current_utc_time)
    updated_at = db.Column(db.DateTime, default=get_current_utc_time, onupdate=get_current_utc_time)

    reservations = db.relationship('Reservation', backref='user', lazy='dynamic')
    orders = db.relationship('Order', backref='user', lazy='dynamic')
    notifications = db.relationship('Notification', backref='user', lazy='dynamic')

    def set_password(self, password):
        self.password_hash = generate_password_hash(password, method='pbkdf2:sha256')

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def is_locked(self):
        if self.locked_until is None:
            return False
        return get_current_utc_time() < self.locked_until

    def increment_login_attempts(self):
        from config import Config
        if self.login_attempts is None:
            self.login_attempts = 0
        self.login_attempts += 1
        
        if self.login_attempts >= Config.LOGIN_MAX_ATTEMPTS:
            self.locked_until = get_current_utc_time() + timedelta(minutes=Config.LOGIN_LOCKOUT_MINUTES)
        
        db.session.commit()

    def reset_login_attempts(self):
        self.login_attempts = 0
        self.locked_until = None
        db.session.commit()

    def get_balance_decimal(self):
        return safe_decimal(self.balance)

    def set_balance_decimal(self, value):
        self.balance = decimal_to_float(value)

    def __repr__(self):
        return f'<User {self.username}>'


@login_manager.user_loader
def load_user(id):
    return User.query.get(int(id))


class ChargingStation(db.Model):
    VALID_STATUSES = ['可用', '不可用', '维护中']
    VALID_TYPES = ['交流桩', '直流桩', '交直流一体']

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    location = db.Column(db.String(200), nullable=False)
    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)
    type = db.Column(db.String(50), default='交流桩')
    power = db.Column(db.Float, default=7.0)
    status = db.Column(db.String(20), default='可用')
    price_per_hour = db.Column(db.Float, default=2.0)
    qr_code = db.Column(db.String(500))
    description = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=get_current_utc_time)
    updated_at = db.Column(db.DateTime, default=get_current_utc_time, onupdate=get_current_utc_time)

    reservations = db.relationship('Reservation', backref='station', lazy='dynamic')

    def is_available(self, start_time, end_time):
        if self.status != '可用':
            return False
        
        overlapping_reservations = Reservation.query.filter(
            Reservation.station_id == self.id,
            Reservation.status.in_(['已预约', '充电中']),
            Reservation.start_time < end_time,
            Reservation.end_time > start_time
        ).all()
        return len(overlapping_reservations) == 0

    def get_available_slots(self, date):
        start_of_day = datetime.combine(date, datetime.min.time())
        end_of_day = start_of_day + timedelta(days=1)
        
        reservations = Reservation.query.filter(
            Reservation.station_id == self.id,
            Reservation.status.in_(['已预约', '充电中']),
            Reservation.start_time < end_of_day,
            Reservation.end_time > start_of_day
        ).all()
        
        slots = []
        current_time = start_of_day
        
        while current_time < end_of_day:
            slot_end = current_time + timedelta(hours=1)
            is_available = True
            
            for res in reservations:
                if (current_time < res.end_time) and (slot_end > res.start_time):
                    is_available = False
                    break
            
            slots.append({
                'start': current_time,
                'end': slot_end,
                'available': is_available
            })
            
            current_time = slot_end
        
        return slots

    def get_price_decimal(self):
        return safe_decimal(self.price_per_hour)

    def __repr__(self):
        return f'<ChargingStation {self.name}>'


class Reservation(db.Model):
    VALID_STATUSES = ['已预约', '待支付', '充电中', '已完成', '已取消', '已超时']

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    station_id = db.Column(db.Integer, db.ForeignKey('charging_station.id'), nullable=False)
    start_time = db.Column(db.DateTime, nullable=False)
    end_time = db.Column(db.DateTime, nullable=False)
    status = db.Column(db.String(20), default='已预约')
    qr_code = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, default=get_current_utc_time)
    updated_at = db.Column(db.DateTime, default=get_current_utc_time, onupdate=get_current_utc_time)

    orders = db.relationship('Order', backref='reservation', lazy='dynamic')

    def calculate_duration_hours(self):
        delta = self.end_time - self.start_time
        hours = delta.total_seconds() / 3600
        return Decimal(str(hours))

    def calculate_charging_fee(self):
        duration = self.calculate_duration_hours()
        station = ChargingStation.query.get(self.station_id)
        price = station.get_price_decimal()
        fee = duration * price
        return fee.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

    def calculate_overtime_fee(self, actual_end_time=None):
        if actual_end_time is None:
            actual_end_time = get_current_utc_time()
        
        if actual_end_time <= self.end_time:
            return Decimal('0.00')
        
        from config import Config
        overtime_seconds = (actual_end_time - self.end_time).total_seconds()
        overtime_hours = Decimal(str(overtime_seconds / 3600))
        overtime_fee = overtime_hours * Config.OVERTIME_FEE_PER_HOUR
        return overtime_fee.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)

    def is_valid_status(self, status):
        return status in self.VALID_STATUSES

    def __repr__(self):
        return f'<Reservation {self.id} - {self.status}>'


class Order(db.Model):
    VALID_STATUSES = ['待支付', '已支付', '已完成', '已取消', '已退款', '部分支付']

    id = db.Column(db.Integer, primary_key=True)
    order_no = db.Column(db.String(50), unique=True, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    reservation_id = db.Column(db.Integer, db.ForeignKey('reservation.id'), nullable=True)
    station_id = db.Column(db.Integer, db.ForeignKey('charging_station.id'), nullable=False)
    
    charging_fee = db.Column(db.Float, default=0.0)
    overtime_fee = db.Column(db.Float, default=0.0)
    total_amount = db.Column(db.Float, default=0.0)
    paid_amount = db.Column(db.Float, default=0.0)
    
    payment_method = db.Column(db.String(50))
    payment_time = db.Column(db.DateTime)
    status = db.Column(db.String(20), default='待支付')
    
    actual_start_time = db.Column(db.DateTime)
    actual_end_time = db.Column(db.DateTime)
    
    created_at = db.Column(db.DateTime, default=get_current_utc_time)
    updated_at = db.Column(db.DateTime, default=get_current_utc_time, onupdate=get_current_utc_time)

    def generate_order_no(self):
        import random
        timestamp = get_current_utc_time().strftime('%Y%m%d%H%M%S')
        random_num = ''.join([str(random.randint(0, 9)) for _ in range(6)])
        self.order_no = f'CS{timestamp}{random_num}'

    def get_charging_fee_decimal(self):
        return safe_decimal(self.charging_fee)

    def get_overtime_fee_decimal(self):
        return safe_decimal(self.overtime_fee)

    def get_total_amount_decimal(self):
        return safe_decimal(self.total_amount)

    def get_paid_amount_decimal(self):
        return safe_decimal(self.paid_amount)

    def set_charging_fee_decimal(self, value):
        self.charging_fee = decimal_to_float(value)

    def set_overtime_fee_decimal(self, value):
        self.overtime_fee = decimal_to_float(value)

    def set_total_amount_decimal(self, value):
        self.total_amount = decimal_to_float(value)

    def set_paid_amount_decimal(self, value):
        self.paid_amount = decimal_to_float(value)

    def is_valid_status(self, status):
        return status in self.VALID_STATUSES

    def can_pay(self):
        return self.status == '待支付'

    def can_refund(self):
        return self.status in ['已支付', '部分支付']

    def __repr__(self):
        return f'<Order {self.order_no}>'


class Notification(db.Model):
    VALID_TYPES = ['系统通知', '预约通知', '支付通知', '充电通知', '异常提醒', '活动通知']

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    title = db.Column(db.String(100), nullable=False)
    content = db.Column(db.Text, nullable=False)
    type = db.Column(db.String(50), default='系统通知')
    is_read = db.Column(db.Boolean, default=False)
    read_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=get_current_utc_time)

    def mark_as_read(self):
        if not self.is_read:
            self.is_read = True
            self.read_at = get_current_utc_time()
            db.session.commit()

    def is_valid_type(self, notification_type):
        return notification_type in self.VALID_TYPES

    def __repr__(self):
        return f'<Notification {self.title}>'
