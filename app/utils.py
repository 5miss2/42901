import re
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from flask import current_app
from app import db
from app.models import Notification
import qrcode
import io
import base64
import logging

logger = logging.getLogger(__name__)

USERNAME_PATTERN = re.compile(r'^[a-zA-Z0-9_]{3,20}$')
EMAIL_PATTERN = re.compile(r'^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$')
PHONE_PATTERN = re.compile(r'^1[3-9]\d{9}$')

MAX_RECHARGE_AMOUNT = Decimal('10000.00')
MIN_RECHARGE_AMOUNT = Decimal('0.01')
MAX_BALANCE = Decimal('100000.00')


def get_current_utc_time():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def validate_username(username):
    if not username or not isinstance(username, str):
        return False, '用户名不能为空'
    
    username = username.strip()
    
    if len(username) < 3:
        return False, '用户名长度至少3个字符'
    
    if len(username) > 20:
        return False, '用户名长度不能超过20个字符'
    
    if not USERNAME_PATTERN.match(username):
        return False, '用户名只能包含字母、数字和下划线'
    
    return True, username


def validate_email(email):
    if not email or not isinstance(email, str):
        return False, '邮箱不能为空'
    
    email = email.strip()
    
    if len(email) > 120:
        return False, '邮箱长度不能超过120个字符'
    
    if not EMAIL_PATTERN.match(email):
        return False, '请输入有效的邮箱地址'
    
    return True, email.lower()


def validate_phone(phone):
    if not phone or not isinstance(phone, str):
        return True, ''
    
    phone = phone.strip()
    
    if not phone:
        return True, ''
    
    if not PHONE_PATTERN.match(phone):
        return False, '请输入有效的手机号码'
    
    return True, phone


def validate_password(password):
    if not password or not isinstance(password, str):
        return False, '密码不能为空'
    
    if len(password) < 6:
        return False, '密码长度至少6个字符'
    
    if len(password) > 128:
        return False, '密码长度不能超过128个字符'
    
    return True, password


def validate_amount(amount_str, min_amount=MIN_RECHARGE_AMOUNT, max_amount=MAX_RECHARGE_AMOUNT):
    try:
        amount = Decimal(str(amount_str))
    except (ValueError, TypeError, InvalidOperation):
        return False, '请输入有效的金额'
    
    if amount < min_amount:
        return False, f'金额不能小于 ¥{min_amount}'
    
    if amount > max_amount:
        return False, f'金额不能超过 ¥{max_amount}'
    
    amount = amount.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    
    return True, amount


def safe_float_to_decimal(value):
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


def generate_qr_code(data):
    try:
        qr = qrcode.QRCode(
            version=1,
            error_correction=qrcode.constants.ERROR_CORRECT_L,
            box_size=10,
            border=4,
        )
        qr.add_data(data)
        qr.make(fit=True)
        
        img = qr.make_image(fill_color="black", back_color="white")
        
        buffered = io.BytesIO()
        img.save(buffered, format="PNG")
        img_str = base64.b64encode(buffered.getvalue()).decode()
        
        return f"data:image/png;base64,{img_str}"
    except Exception as e:
        logger.error(f"生成二维码失败: {str(e)}")
        return None


def create_notification(user_id, title, content, notification_type='系统通知', commit=True):
    try:
        if not title or not content:
            logger.warning("通知标题或内容为空")
            return False
        
        if len(title) > 100:
            title = title[:100]
        
        notification = Notification(
            user_id=user_id,
            title=title,
            content=content,
            type=notification_type
        )
        db.session.add(notification)
        
        if commit:
            db.session.commit()
        
        logger.info(f"通知已创建: user_id={user_id}, title={title}")
        return True
    except Exception as e:
        logger.error(f"创建通知失败: {str(e)}")
        if commit:
            db.session.rollback()
        return False


def log_operation(user_id, operation, details=None):
    log_message = f"用户操作: user_id={user_id}, operation={operation}"
    if details:
        log_message += f", details={details}"
    logger.info(log_message)


def sanitize_input(input_str, max_length=None):
    if input_str is None:
        return ''
    
    if not isinstance(input_str, str):
        input_str = str(input_str)
    
    input_str = input_str.strip()
    
    if max_length and len(input_str) > max_length:
        input_str = input_str[:max_length]
    
    dangerous_chars = ['<', '>', '"', "'", '\\', ';', '--']
    for char in dangerous_chars:
        input_str = input_str.replace(char, '')
    
    return input_str


class InvalidOperation(Exception):
    pass


def is_valid_status(status, valid_statuses):
    return status in valid_statuses


def get_paginated_query(query, page, per_page=20):
    try:
        page = int(page)
        if page < 1:
            page = 1
    except (ValueError, TypeError):
        page = 1
    
    return query.paginate(page=page, per_page=per_page, error_out=False)
