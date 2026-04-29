from flask import Blueprint, render_template, redirect, url_for, request, flash
from flask_login import login_user, logout_user, login_required, current_user
from flask_wtf.csrf import generate_csrf
from app import db
from app.models import User, get_current_utc_time, FeeCalculationLog
from app.utils import (
    validate_username, validate_email, validate_phone, validate_password,
    validate_amount, create_notification, log_operation,
    MAX_RECHARGE_AMOUNT, MIN_RECHARGE_AMOUNT, MAX_BALANCE
)
from decimal import Decimal
import logging
import json

logger = logging.getLogger(__name__)

auth = Blueprint('auth', __name__)


@auth.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('main.index'))
    
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        remember = request.form.get('remember', False)
        
        if not username or not password:
            flash('请输入用户名和密码', 'danger')
            return redirect(url_for('auth.login'))
        
        user = User.query.filter_by(username=username).first()
        
        if user:
            if user.is_locked():
                remaining_minutes = int((user.locked_until - get_current_utc_time()).total_seconds() / 60) + 1
                flash(f'账户已被锁定，请 {remaining_minutes} 分钟后重试', 'danger')
                log_operation(user.id, 'LOGIN_FAILED_LOCKED', f'账户被锁定')
                return redirect(url_for('auth.login'))
            
            if not user.check_password(password):
                user.increment_login_attempts()
                flash('用户名或密码错误', 'danger')
                log_operation(user.id, 'LOGIN_FAILED', f'密码错误')
                return redirect(url_for('auth.login'))
        else:
            flash('用户名或密码错误', 'danger')
            return redirect(url_for('auth.login'))
        
        user.reset_login_attempts()
        login_user(user, remember=remember)
        log_operation(user.id, 'LOGIN_SUCCESS', '登录成功')
        
        next_page = request.args.get('next')
        if not next_page or not next_page.startswith('/'):
            if user.is_admin:
                next_page = url_for('admin.dashboard')
            else:
                next_page = url_for('main.index')
        
        return redirect(next_page)
    
    csrf_token = generate_csrf()
    return render_template('auth/login.html', csrf_token=csrf_token)


@auth.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('main.index'))
    
    if request.method == 'POST':
        username = request.form.get('username', '')
        email = request.form.get('email', '')
        password = request.form.get('password', '')
        password2 = request.form.get('password2', '')
        real_name = request.form.get('real_name', '')
        phone = request.form.get('phone', '')
        
        is_valid, username_or_error = validate_username(username)
        if not is_valid:
            flash(username_or_error, 'danger')
            return redirect(url_for('auth.register'))
        username = username_or_error
        
        is_valid, email_or_error = validate_email(email)
        if not is_valid:
            flash(email_or_error, 'danger')
            return redirect(url_for('auth.register'))
        email = email_or_error
        
        is_valid, phone_or_error = validate_phone(phone)
        if not is_valid:
            flash(phone_or_error, 'danger')
            return redirect(url_for('auth.register'))
        phone = phone_or_error
        
        is_valid, password_or_error = validate_password(password)
        if not is_valid:
            flash(password_or_error, 'danger')
            return redirect(url_for('auth.register'))
        
        if password != password2:
            flash('两次密码输入不一致', 'danger')
            return redirect(url_for('auth.register'))
        
        existing_user = User.query.filter_by(username=username).first()
        if existing_user:
            flash('用户名已被使用', 'danger')
            return redirect(url_for('auth.register'))
        
        existing_email = User.query.filter_by(email=email).first()
        if existing_email:
            flash('邮箱已被注册', 'danger')
            return redirect(url_for('auth.register'))
        
        try:
            user = User(
                username=username,
                email=email,
                real_name=real_name[:80] if real_name else '',
                phone=phone[:20] if phone else '',
                balance=0.0
            )
            user.set_password(password)
            
            db.session.add(user)
            db.session.flush()
            
            create_notification(
                user.id,
                '欢迎注册',
                f'欢迎您注册充电桩预约系统！您的用户名是：{username}',
                '系统通知',
                commit=False
            )
            
            db.session.commit()
            log_operation(user.id, 'REGISTER_SUCCESS', f'用户注册成功')
            
            flash('注册成功！请登录', 'success')
            return redirect(url_for('auth.login'))
            
        except Exception as e:
            logger.error(f'注册失败: {str(e)}')
            db.session.rollback()
            flash('注册失败，请稍后重试', 'danger')
            return redirect(url_for('auth.register'))
    
    csrf_token = generate_csrf()
    return render_template('auth/register.html', csrf_token=csrf_token)


@auth.route('/logout')
@login_required
def logout():
    log_operation(current_user.id, 'LOGOUT', '用户退出登录')
    logout_user()
    flash('已退出登录', 'info')
    return redirect(url_for('auth.login'))


@auth.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    if request.method == 'POST':
        email = request.form.get('email', '')
        real_name = request.form.get('real_name', '')
        phone = request.form.get('phone', '')
        new_password = request.form.get('new_password', '')
        confirm_password = request.form.get('confirm_password', '')
        
        is_valid, email_or_error = validate_email(email)
        if not is_valid:
            flash(email_or_error, 'danger')
            return redirect(url_for('auth.profile'))
        email = email_or_error
        
        is_valid, phone_or_error = validate_phone(phone)
        if not is_valid:
            flash(phone_or_error, 'danger')
            return redirect(url_for('auth.profile'))
        phone = phone_or_error
        
        if email != current_user.email:
            existing_email = User.query.filter_by(email=email).first()
            if existing_email:
                flash('邮箱已被使用', 'danger')
                return redirect(url_for('auth.profile'))
        
        current_user.email = email
        current_user.real_name = real_name[:80] if real_name else ''
        current_user.phone = phone[:20] if phone else ''
        
        if new_password:
            is_valid, password_or_error = validate_password(new_password)
            if not is_valid:
                flash(password_or_error, 'danger')
                return redirect(url_for('auth.profile'))
            
            if new_password != confirm_password:
                flash('两次密码输入不一致', 'danger')
                return redirect(url_for('auth.profile'))
            
            current_user.set_password(new_password)
            log_operation(current_user.id, 'PASSWORD_CHANGED', '用户修改密码')
        
        try:
            db.session.commit()
            log_operation(current_user.id, 'PROFILE_UPDATED', '用户更新个人信息')
            flash('个人信息更新成功', 'success')
        except Exception as e:
            logger.error(f'更新个人信息失败: {str(e)}')
            db.session.rollback()
            flash('更新失败，请稍后重试', 'danger')
        
        return redirect(url_for('auth.profile'))
    
    return render_template('auth/profile.html')


@auth.route('/recharge', methods=['GET', 'POST'])
@login_required
def recharge():
    if request.method == 'POST':
        amount_str = request.form.get('amount', '0')
        
        is_valid, amount = validate_amount(
            amount_str,
            min_amount=MIN_RECHARGE_AMOUNT,
            max_amount=MAX_RECHARGE_AMOUNT
        )
        
        if not is_valid:
            flash(amount, 'danger')
            return redirect(url_for('auth.recharge'))
        
        current_balance = current_user.get_balance_decimal()
        new_balance = current_balance + amount
        
        if new_balance > MAX_BALANCE:
            flash(f'账户余额不能超过 ¥{MAX_BALANCE}', 'danger')
            return redirect(url_for('auth.recharge'))
        
        try:
            current_user.set_balance_decimal(new_balance)
            
            FeeCalculationLog.create_log(
                user_id=current_user.id,
                fee_type='recharge',
                amount=amount,
                before_balance=current_balance,
                after_balance=new_balance,
                description='账户充值'
            )
            
            db.session.commit()
            
            log_operation(
                current_user.id,
                'RECHARGE',
                f'充值金额: ¥{amount}, 充值后余额: ¥{new_balance}'
            )
            
            create_notification(
                current_user.id,
                '充值成功',
                f'您已成功充值 ¥{amount}，当前余额：¥{new_balance}',
                '系统通知'
            )
            
            flash(f'充值成功！已充值 ¥{amount:.2f}', 'success')
            
        except Exception as e:
            logger.error(f'充值失败: {str(e)}')
            db.session.rollback()
            flash('充值失败，请稍后重试', 'danger')
        
        return redirect(url_for('auth.profile'))
    
    return render_template(
        'auth/recharge.html',
        max_amount=MAX_RECHARGE_AMOUNT,
        min_amount=MIN_RECHARGE_AMOUNT
    )
