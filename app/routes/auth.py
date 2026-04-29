from flask import Blueprint, render_template, redirect, url_for, request, flash
from flask_login import login_user, logout_user, login_required, current_user
from app import db
from app.models import User

auth = Blueprint('auth', __name__)


@auth.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('main.index'))
    
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        remember = request.form.get('remember', False)
        
        user = User.query.filter_by(username=username).first()
        
        if not user or not user.check_password(password):
            flash('用户名或密码错误', 'danger')
            return redirect(url_for('auth.login'))
        
        login_user(user, remember=remember)
        
        next_page = request.args.get('next')
        if not next_page or not next_page.startswith('/'):
            if user.is_admin:
                next_page = url_for('admin.dashboard')
            else:
                next_page = url_for('main.index')
        
        return redirect(next_page)
    
    return render_template('auth/login.html')


@auth.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('main.index'))
    
    if request.method == 'POST':
        username = request.form.get('username')
        email = request.form.get('email')
        password = request.form.get('password')
        password2 = request.form.get('password2')
        real_name = request.form.get('real_name', '')
        phone = request.form.get('phone', '')
        
        if not username or not email or not password or not password2:
            flash('请填写所有必填项', 'danger')
            return redirect(url_for('auth.register'))
        
        if password != password2:
            flash('两次密码输入不一致', 'danger')
            return redirect(url_for('auth.register'))
        
        if len(password) < 6:
            flash('密码长度至少6位', 'danger')
            return redirect(url_for('auth.register'))
        
        existing_user = User.query.filter_by(username=username).first()
        if existing_user:
            flash('用户名已被使用', 'danger')
            return redirect(url_for('auth.register'))
        
        existing_email = User.query.filter_by(email=email).first()
        if existing_email:
            flash('邮箱已被注册', 'danger')
            return redirect(url_for('auth.register'))
        
        user = User(
            username=username,
            email=email,
            real_name=real_name,
            phone=phone
        )
        user.set_password(password)
        
        try:
            db.session.add(user)
            db.session.commit()
            flash('注册成功！请登录', 'success')
            return redirect(url_for('auth.login'))
        except Exception as e:
            db.session.rollback()
            flash('注册失败，请稍后重试', 'danger')
            return redirect(url_for('auth.register'))
    
    return render_template('auth/register.html')


@auth.route('/logout')
@login_required
def logout():
    logout_user()
    flash('已退出登录', 'info')
    return redirect(url_for('auth.login'))


@auth.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    if request.method == 'POST':
        email = request.form.get('email')
        real_name = request.form.get('real_name', '')
        phone = request.form.get('phone', '')
        new_password = request.form.get('new_password')
        confirm_password = request.form.get('confirm_password')
        
        if email != current_user.email:
            existing_email = User.query.filter_by(email=email).first()
            if existing_email:
                flash('邮箱已被使用', 'danger')
                return redirect(url_for('auth.profile'))
        
        current_user.email = email
        current_user.real_name = real_name
        current_user.phone = phone
        
        if new_password:
            if new_password != confirm_password:
                flash('两次密码输入不一致', 'danger')
                return redirect(url_for('auth.profile'))
            if len(new_password) < 6:
                flash('密码长度至少6位', 'danger')
                return redirect(url_for('auth.profile'))
            current_user.set_password(new_password)
        
        try:
            db.session.commit()
            flash('个人信息更新成功', 'success')
        except Exception as e:
            db.session.rollback()
            flash('更新失败，请稍后重试', 'danger')
        
        return redirect(url_for('auth.profile'))
    
    return render_template('auth/profile.html')


@auth.route('/recharge', methods=['GET', 'POST'])
@login_required
def recharge():
    if request.method == 'POST':
        amount = request.form.get('amount', type=float)
        
        if not amount or amount <= 0:
            flash('请输入有效的充值金额', 'danger')
            return redirect(url_for('auth.recharge'))
        
        try:
            current_user.balance += amount
            db.session.commit()
            flash(f'充值成功！已充值 ¥{amount:.2f}', 'success')
        except Exception as e:
            db.session.rollback()
            flash('充值失败，请稍后重试', 'danger')
        
        return redirect(url_for('auth.profile'))
    
    return render_template('auth/recharge.html')
