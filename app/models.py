from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP, ROUND_CEILING
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import UserMixin
from app import db, login_manager
import logging

logger = logging.getLogger(__name__)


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


def round_up_decimal(value, decimal_places=2):
    multiplier = Decimal('10') ** decimal_places
    return (value * multiplier).to_integral_value(rounding=ROUND_CEILING) / multiplier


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
    fee_logs = db.relationship('FeeCalculationLog', backref='user', lazy='dynamic')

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
    overtime_fee_per_hour = db.Column(db.Float, default=5.0)
    free_overtime_minutes = db.Column(db.Integer, default=15)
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

    def get_overtime_fee_decimal(self):
        return safe_decimal(self.overtime_fee_per_hour)

    def is_valid_status(self, status):
        return status in self.VALID_STATUSES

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
    fee_logs = db.relationship('FeeCalculationLog', backref='reservation', lazy='dynamic')

    def calculate_duration_hours(self):
        delta = self.end_time - self.start_time
        hours = delta.total_seconds() / 3600
        return Decimal(str(hours))

    def calculate_charging_fee(self):
        duration = self.calculate_duration_hours()
        station = ChargingStation.query.get(self.station_id)
        if not station:
            logger.error(f'Reservation {self.id}: Station not found')
            return Decimal('0.00')
        
        price = station.get_price_decimal()
        fee = duration * price
        result = fee.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        
        logger.info(f'calculate_charging_fee: reservation={self.id}, duration={duration}h, price={price}, fee={result}')
        return result

    def calculate_overtime_fee(self, actual_end_time=None):
        if actual_end_time is None:
            actual_end_time = get_current_utc_time()
        
        if actual_end_time <= self.end_time:
            return Decimal('0.00')
        
        station = ChargingStation.query.get(self.station_id)
        if not station:
            logger.error(f'Reservation {self.id}: Station not found')
            return Decimal('0.00')
        
        from config import Config
        
        free_minutes = station.free_overtime_minutes
        if free_minutes is None:
            free_minutes = Config.FREE_OVERTIME_MINUTES
        
        overtime_seconds = (actual_end_time - self.end_time).total_seconds()
        overtime_minutes = int(overtime_seconds / 60)
        
        if overtime_minutes <= free_minutes:
            logger.info(f'calculate_overtime_fee: reservation={self.id}, overtime={overtime_minutes}min <= free={free_minutes}min, fee=0')
            return Decimal('0.00')
        
        chargeable_minutes = overtime_minutes - free_minutes
        unit_minutes = Config.OVERTIME_CHARGE_UNIT_MINUTES
        
        units = (chargeable_minutes + unit_minutes - 1) // unit_minutes
        
        overtime_fee_per_hour = station.get_overtime_fee_decimal()
        if overtime_fee_per_hour == Decimal('0.00'):
            overtime_fee_per_hour = Config.OVERTIME_FEE_PER_HOUR
        
        fee_per_unit = overtime_fee_per_hour * Decimal(str(unit_minutes)) / Decimal('60')
        fee_per_unit = fee_per_unit.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        
        total_fee = fee_per_unit * Decimal(str(units))
        total_fee = total_fee.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        
        min_charge = Config.OVERTIME_MIN_CHARGE
        if total_fee < min_charge:
            total_fee = min_charge
        
        logger.info(
            f'calculate_overtime_fee: reservation={self.id}, '
            f'actual_end={actual_end_time}, scheduled_end={self.end_time}, '
            f'overtime_min={overtime_minutes}, free_min={free_minutes}, '
            f'chargeable_min={chargeable_minutes}, units={units}, '
            f'fee_per_unit={fee_per_unit}, total_fee={total_fee}'
        )
        
        return total_fee

    def calculate_cancellation_fee(self):
        from config import Config
        
        order = Order.query.filter_by(reservation_id=self.id).first()
        if not order:
            return Decimal('0.00'), '无订单记录'
        
        if order.status == '待支付':
            return Decimal('0.00'), '订单未支付'
        
        if order.status not in ['已支付', '部分支付']:
            return Decimal('0.00'), '订单不可取消'
        
        now = get_current_utc_time()
        time_until_start = self.start_time - now
        
        if time_until_start.total_seconds() <= 0:
            charging_fee = order.get_charging_fee_decimal()
            return charging_fee, '预约时间已开始，收取全额费用'
        
        free_cancel_minutes = Config.CANCELLATION_FREE_MINUTES
        if time_until_start.total_seconds() >= free_cancel_minutes * 60:
            return Decimal('0.00'), f'提前{free_cancel_minutes}分钟以上取消，全额退款'
        
        charging_fee = order.get_charging_fee_decimal()
        fee_rate = Config.CANCELLATION_FEE_RATE
        cancellation_fee = charging_fee * fee_rate
        cancellation_fee = cancellation_fee.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        
        min_fee = Config.CANCELLATION_FEE_MIN
        max_fee = Config.CANCELLATION_FEE_MAX
        
        if cancellation_fee < min_fee:
            cancellation_fee = min_fee
        if cancellation_fee > max_fee:
            cancellation_fee = max_fee
        
        logger.info(
            f'calculate_cancellation_fee: reservation={self.id}, '
            f'time_until_start={time_until_start}, charging_fee={charging_fee}, '
            f'cancellation_fee={cancellation_fee}'
        )
        
        return cancellation_fee, f'提前取消，收取{int(fee_rate*100)}%取消费用'

    def get_cancellation_refund_amount(self):
        order = Order.query.filter_by(reservation_id=self.id).first()
        if not order:
            return Decimal('0.00'), '无订单记录'
        
        paid_amount = order.get_paid_amount_decimal()
        if paid_amount <= Decimal('0.00'):
            return Decimal('0.00'), '订单未支付'
        
        cancellation_fee, reason = self.calculate_cancellation_fee()
        refund_amount = paid_amount - cancellation_fee
        
        if refund_amount < Decimal('0.00'):
            refund_amount = Decimal('0.00')
        
        logger.info(
            f'get_cancellation_refund_amount: reservation={self.id}, '
            f'paid={paid_amount}, cancellation_fee={cancellation_fee}, '
            f'refund={refund_amount}'
        )
        
        return refund_amount, reason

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
    refund_amount = db.Column(db.Float, default=0.0)
    cancellation_fee = db.Column(db.Float, default=0.0)
    
    payment_method = db.Column(db.String(50))
    payment_time = db.Column(db.DateTime)
    status = db.Column(db.String(20), default='待支付')
    
    actual_start_time = db.Column(db.DateTime)
    actual_end_time = db.Column(db.DateTime)
    
    created_at = db.Column(db.DateTime, default=get_current_utc_time)
    updated_at = db.Column(db.DateTime, default=get_current_utc_time, onupdate=get_current_utc_time)

    fee_logs = db.relationship('FeeCalculationLog', backref='order', lazy='dynamic')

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

    def get_refund_amount_decimal(self):
        return safe_decimal(self.refund_amount)

    def get_cancellation_fee_decimal(self):
        return safe_decimal(self.cancellation_fee)

    def set_charging_fee_decimal(self, value):
        self.charging_fee = decimal_to_float(value)

    def set_overtime_fee_decimal(self, value):
        self.overtime_fee = decimal_to_float(value)

    def set_total_amount_decimal(self, value):
        self.total_amount = decimal_to_float(value)

    def set_paid_amount_decimal(self, value):
        self.paid_amount = decimal_to_float(value)

    def set_refund_amount_decimal(self, value):
        self.refund_amount = decimal_to_float(value)

    def set_cancellation_fee_decimal(self, value):
        self.cancellation_fee = decimal_to_float(value)

    def get_unpaid_amount(self):
        total = self.get_total_amount_decimal()
        paid = self.get_paid_amount_decimal()
        return max(total - paid, Decimal('0.00'))

    def is_valid_status(self, status):
        return status in self.VALID_STATUSES

    def can_pay(self):
        return self.status == '待支付'

    def can_refund(self):
        return self.status in ['已支付', '部分支付']

    def has_overtime_fee(self):
        return self.get_overtime_fee_decimal() > Decimal('0.00')

    def has_unpaid_overtime_fee(self):
        if not self.has_overtime_fee():
            return False
        unpaid = self.get_unpaid_amount()
        return unpaid > Decimal('0.00')

    def __repr__(self):
        return f'<Order {self.order_no}>'


class FeeCalculationLog(db.Model):
    FEE_TYPES = [
        'charging_fee',
        'overtime_fee',
        'cancellation_fee',
        'refund',
        'recharge',
        'payment',
        'system_adjustment'
    ]

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    reservation_id = db.Column(db.Integer, db.ForeignKey('reservation.id'), nullable=True)
    order_id = db.Column(db.Integer, db.ForeignKey('order.id'), nullable=True)
    
    fee_type = db.Column(db.String(50), nullable=False)
    amount = db.Column(db.Float, default=0.0)
    before_balance = db.Column(db.Float, default=0.0)
    after_balance = db.Column(db.Float, default=0.0)
    
    description = db.Column(db.Text)
    details = db.Column(db.Text)
    
    created_at = db.Column(db.DateTime, default=get_current_utc_time)

    def get_amount_decimal(self):
        return safe_decimal(self.amount)

    def get_before_balance_decimal(self):
        return safe_decimal(self.before_balance)

    def get_after_balance_decimal(self):
        return safe_decimal(self.after_balance)

    @staticmethod
    def create_log(user_id, fee_type, amount, before_balance, after_balance, 
                   reservation_id=None, order_id=None, description='', details=''):
        from app import db
        
        log = FeeCalculationLog(
            user_id=user_id,
            reservation_id=reservation_id,
            order_id=order_id,
            fee_type=fee_type,
            amount=decimal_to_float(amount),
            before_balance=decimal_to_float(before_balance),
            after_balance=decimal_to_float(after_balance),
            description=description,
            details=details
        )
        db.session.add(log)
        
        logger.info(
            f'FeeCalculationLog: user={user_id}, type={fee_type}, '
            f'amount={amount}, before={before_balance}, after={after_balance}, '
            f'desc={description}'
        )
        
        return log

    def __repr__(self):
        return f'<FeeCalculationLog {self.id} - {self.fee_type}>'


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
