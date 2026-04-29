from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from flask_login import login_required, current_user
from functools import wraps
from app import db
from app.models import (
    User, ChargingStation, Reservation, Order, Notification, 
    get_current_utc_time, safe_decimal
)
from app.utils import generate_qr_code, create_notification, log_operation, sanitize_input
from decimal import Decimal
from datetime import datetime, timedelta
import logging

logger = logging.getLogger(__name__)

admin = Blueprint('admin', __name__)


def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            flash('您没有权限访问此页面', 'danger')
            return redirect(url_for('main.index'))
        return f(*args, **kwargs)
    return decorated_function


@admin.route('/')
@login_required
@admin_required
def dashboard():
    now = get_current_utc_time()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    
    total_users = User.query.count()
    total_stations = ChargingStation.query.count()
    available_stations = ChargingStation.query.filter_by(status='可用').count()
    total_reservations = Reservation.query.count()
    today_reservations = Reservation.query.filter(
        Reservation.created_at >= today_start
    ).count()
    total_orders = Order.query.count()
    today_orders = Order.query.filter(
        Order.created_at >= today_start
    ).count()
    
    total_revenue_result = db.session.query(db.func.sum(Order.paid_amount)).filter(
        Order.status == '已支付'
    ).scalar()
    total_revenue = safe_decimal(total_revenue_result)
    
    recent_orders = Order.query.order_by(Order.created_at.desc()).limit(10).all()
    recent_reservations = Reservation.query.order_by(Reservation.created_at.desc()).limit(10).all()
    
    return render_template(
        'admin/dashboard.html',
        total_users=total_users,
        total_stations=total_stations,
        available_stations=available_stations,
        total_reservations=total_reservations,
        today_reservations=today_reservations,
        total_orders=total_orders,
        today_orders=today_orders,
        total_revenue=total_revenue,
        recent_orders=recent_orders,
        recent_reservations=recent_reservations
    )


@admin.route('/users')
@login_required
@admin_required
def users():
    search = request.args.get('search', '')
    query = User.query
    
    if search:
        search = sanitize_input(search, max_length=100)
        query = query.filter(
            User.username.contains(search) |
            User.email.contains(search) |
            User.real_name.contains(search)
        )
    
    users_list = query.order_by(User.created_at.desc()).all()
    
    return render_template('admin/users.html', users=users_list, search=search)


@admin.route('/users/<int:user_id>')
@login_required
@admin_required
def user_detail(user_id):
    user_obj = User.query.get_or_404(user_id)
    user_reservations = Reservation.query.filter_by(user_id=user_id).order_by(
        Reservation.created_at.desc()
    ).limit(10).all()
    user_orders = Order.query.filter_by(user_id=user_id).order_by(
        Order.created_at.desc()
    ).limit(10).all()
    
    return render_template(
        'admin/user_detail.html',
        user=user_obj,
        reservations=user_reservations,
        orders=user_orders
    )


@admin.route('/stations')
@login_required
@admin_required
def stations():
    status = request.args.get('status', '')
    query = ChargingStation.query
    
    if status:
        if not ChargingStation.is_valid_status(None, status):
            flash('无效的充电桩状态', 'warning')
        else:
            query = query.filter_by(status=status)
    
    stations_list = query.order_by(ChargingStation.created_at.desc()).all()
    
    return render_template('admin/stations.html', stations=stations_list, current_status=status)


def validate_station_data(name, location, latitude, longitude):
    errors = []
    
    if not name or not isinstance(name, str):
        errors.append('充电桩名称不能为空')
    else:
        name = name.strip()
        if len(name) < 2:
            errors.append('充电桩名称至少2个字符')
        elif len(name) > 100:
            errors.append('充电桩名称不能超过100个字符')
    
    if not location or not isinstance(location, str):
        errors.append('位置不能为空')
    else:
        location = location.strip()
        if len(location) < 5:
            errors.append('位置描述至少5个字符')
        elif len(location) > 200:
            errors.append('位置描述不能超过200个字符')
    
    try:
        latitude = float(latitude)
        if latitude < -90 or latitude > 90:
            errors.append('纬度必须在-90到90之间')
    except (ValueError, TypeError):
        errors.append('请输入有效的纬度值')
    
    try:
        longitude = float(longitude)
        if longitude < -180 or longitude > 180:
            errors.append('经度必须在-180到180之间')
    except (ValueError, TypeError):
        errors.append('请输入有效的经度值')
    
    return errors, name, location, latitude, longitude


@admin.route('/stations/create', methods=['GET', 'POST'])
@login_required
@admin_required
def create_station():
    if request.method == 'POST':
        name = request.form.get('name', '')
        location = request.form.get('location', '')
        latitude = request.form.get('latitude')
        longitude = request.form.get('longitude')
        type_station = request.form.get('type', '交流桩')
        power = request.form.get('power', '7.0')
        status = request.form.get('status', '可用')
        price_per_hour = request.form.get('price_per_hour', '2.0')
        overtime_fee_per_hour = request.form.get('overtime_fee_per_hour', '5.0')
        free_overtime_minutes = request.form.get('free_overtime_minutes', '15')
        description = request.form.get('description', '')
        
        errors, name, location, latitude, longitude = validate_station_data(
            name, location, latitude, longitude
        )
        
        if type_station not in ChargingStation.VALID_TYPES:
            errors.append('无效的充电桩类型')
        
        try:
            power = float(power)
            if power <= 0:
                errors.append('功率必须大于0')
        except (ValueError, TypeError):
            errors.append('请输入有效的功率值')
        
        try:
            price_per_hour = float(price_per_hour)
            if price_per_hour < 0:
                errors.append('价格不能为负数')
        except (ValueError, TypeError):
            errors.append('请输入有效的价格')
        
        try:
            overtime_fee_per_hour = float(overtime_fee_per_hour)
            if overtime_fee_per_hour < 0:
                errors.append('超时费率不能为负数')
        except (ValueError, TypeError):
            errors.append('请输入有效的超时费率')
        
        try:
            free_overtime_minutes = int(free_overtime_minutes)
            if free_overtime_minutes < 0:
                errors.append('免费超时时间不能为负数')
        except (ValueError, TypeError):
            errors.append('请输入有效的免费超时时间')
        
        if errors:
            for error in errors:
                flash(error, 'danger')
            return redirect(url_for('admin.create_station'))
        
        try:
            station = ChargingStation(
                name=name,
                location=location,
                latitude=latitude,
                longitude=longitude,
                type=type_station,
                power=power,
                status=status,
                price_per_hour=price_per_hour,
                overtime_fee_per_hour=overtime_fee_per_hour,
                free_overtime_minutes=free_overtime_minutes,
                description=sanitize_input(description, max_length=500)
            )
            
            db.session.add(station)
            db.session.flush()
            
            qr_data = f"station:{station.id}:{name}:{get_current_utc_time().strftime('%Y%m%d')}"
            qr_code = generate_qr_code(qr_data)
            if qr_code:
                station.qr_code = qr_code
            
            db.session.commit()
            
            log_operation(
                current_user.id,
                'STATION_CREATE',
                f'创建充电桩 #{station.id}: {name}, 价格: ¥{price_per_hour}/小时, 超时费: ¥{overtime_fee_per_hour}/小时, 免费超时: {free_overtime_minutes}分钟'
            )
            
            flash('充电桩创建成功', 'success')
            return redirect(url_for('admin.stations'))
            
        except Exception as e:
            logger.error(f'创建充电桩失败: {str(e)}')
            db.session.rollback()
            flash('创建失败，请稍后重试', 'danger')
            return redirect(url_for('admin.create_station'))
    
    return render_template('admin/station_form.html', station=None)


@admin.route('/stations/<int:station_id>/edit', methods=['GET', 'POST'])
@login_required
@admin_required
def edit_station(station_id):
    station = ChargingStation.query.get_or_404(station_id)
    
    if request.method == 'POST':
        name = request.form.get('name', '')
        location = request.form.get('location', '')
        latitude = request.form.get('latitude')
        longitude = request.form.get('longitude')
        type_station = request.form.get('type', '交流桩')
        power = request.form.get('power', '7.0')
        status = request.form.get('status', '可用')
        price_per_hour = request.form.get('price_per_hour', '2.0')
        overtime_fee_per_hour = request.form.get('overtime_fee_per_hour', '5.0')
        free_overtime_minutes = request.form.get('free_overtime_minutes', '15')
        description = request.form.get('description', '')
        
        errors, name, location, latitude, longitude = validate_station_data(
            name, location, latitude, longitude
        )
        
        if type_station not in ChargingStation.VALID_TYPES:
            errors.append('无效的充电桩类型')
        
        if status not in ChargingStation.VALID_STATUSES:
            errors.append('无效的充电桩状态')
        
        try:
            power = float(power)
            if power <= 0:
                errors.append('功率必须大于0')
        except (ValueError, TypeError):
            errors.append('请输入有效的功率值')
        
        try:
            price_per_hour = float(price_per_hour)
            if price_per_hour < 0:
                errors.append('价格不能为负数')
        except (ValueError, TypeError):
            errors.append('请输入有效的价格')
        
        try:
            overtime_fee_per_hour = float(overtime_fee_per_hour)
            if overtime_fee_per_hour < 0:
                errors.append('超时费率不能为负数')
        except (ValueError, TypeError):
            errors.append('请输入有效的超时费率')
        
        try:
            free_overtime_minutes = int(free_overtime_minutes)
            if free_overtime_minutes < 0:
                errors.append('免费超时时间不能为负数')
        except (ValueError, TypeError):
            errors.append('请输入有效的免费超时时间')
        
        if errors:
            for error in errors:
                flash(error, 'danger')
            return redirect(url_for('admin.edit_station', station_id=station_id))
        
        try:
            station.name = name
            station.location = location
            station.latitude = latitude
            station.longitude = longitude
            station.type = type_station
            station.power = power
            station.status = status
            station.price_per_hour = price_per_hour
            station.overtime_fee_per_hour = overtime_fee_per_hour
            station.free_overtime_minutes = free_overtime_minutes
            station.description = sanitize_input(description, max_length=500)
            
            db.session.commit()
            
            log_operation(
                current_user.id,
                'STATION_UPDATE',
                f'更新充电桩 #{station.id}: {name}, 价格: ¥{price_per_hour}/小时, 超时费: ¥{overtime_fee_per_hour}/小时, 免费超时: {free_overtime_minutes}分钟'
            )
            
            flash('充电桩更新成功', 'success')
            return redirect(url_for('admin.stations'))
            
        except Exception as e:
            logger.error(f'更新充电桩失败: {str(e)}')
            db.session.rollback()
            flash('更新失败，请稍后重试', 'danger')
            return redirect(url_for('admin.edit_station', station_id=station_id))
    
    return render_template('admin/station_form.html', station=station)


@admin.route('/stations/<int:station_id>/delete', methods=['POST'])
@login_required
@admin_required
def delete_station(station_id):
    station = ChargingStation.query.get_or_404(station_id)
    
    related_reservations = Reservation.query.filter_by(station_id=station_id).count()
    if related_reservations > 0:
        flash(f'删除失败，该充电桩有 {related_reservations} 个关联预约记录', 'danger')
        return redirect(url_for('admin.stations'))
    
    try:
        station_name = station.name
        db.session.delete(station)
        db.session.commit()
        
        log_operation(
            current_user.id,
            'STATION_DELETE',
            f'删除充电桩 #{station_id}: {station_name}'
        )
        
        flash('充电桩删除成功', 'success')
    except Exception as e:
        logger.error(f'删除充电桩失败: {str(e)}')
        db.session.rollback()
        flash('删除失败，请稍后重试', 'danger')
    
    return redirect(url_for('admin.stations'))


@admin.route('/reservations')
@login_required
@admin_required
def reservations():
    status = request.args.get('status', '')
    query = Reservation.query
    
    if status:
        if not Reservation.is_valid_status(None, status):
            flash('无效的预约状态', 'warning')
        else:
            query = query.filter_by(status=status)
    
    reservations_list = query.order_by(Reservation.created_at.desc()).all()
    
    return render_template('admin/reservations.html', reservations=reservations_list, current_status=status)


@admin.route('/orders')
@login_required
@admin_required
def orders():
    status = request.args.get('status', '')
    query = Order.query
    
    if status:
        if not Order.is_valid_status(None, status):
            flash('无效的订单状态', 'warning')
        else:
            query = query.filter_by(status=status)
    
    orders_list = query.order_by(Order.created_at.desc()).all()
    
    return render_template('admin/orders.html', orders=orders_list, current_status=status)


@admin.route('/notifications/send', methods=['GET', 'POST'])
@login_required
@admin_required
def send_notification():
    if request.method == 'POST':
        user_id = request.form.get('user_id')
        title = request.form.get('title', '')
        content = request.form.get('content', '')
        notification_type = request.form.get('type', '系统通知')
        
        title = sanitize_input(title, max_length=100)
        content = sanitize_input(content, max_length=1000)
        
        if not title or not content:
            flash('请填写标题和内容', 'danger')
            return redirect(url_for('admin.send_notification'))
        
        if not Notification.is_valid_type(None, notification_type):
            flash('无效的通知类型', 'danger')
            return redirect(url_for('admin.send_notification'))
        
        target_user = None
        if user_id:
            try:
                user_id = int(user_id)
                target_user = User.query.get(user_id)
                if not target_user:
                    flash('指定的用户不存在', 'danger')
                    return redirect(url_for('admin.send_notification'))
            except (ValueError, TypeError):
                flash('无效的用户ID', 'danger')
                return redirect(url_for('admin.send_notification'))
        
        try:
            if target_user:
                create_notification(
                    target_user.id,
                    title,
                    content,
                    notification_type,
                    commit=False
                )
                affected_count = 1
            else:
                users = User.query.all()
                affected_count = 0
                for user in users:
                    create_notification(
                        user.id,
                        title,
                        content,
                        notification_type,
                        commit=False
                    )
                    affected_count += 1
            
            db.session.commit()
            
            log_operation(
                current_user.id,
                'NOTIFICATION_SEND',
                f'发送通知，类型: {notification_type}, 接收用户数: {affected_count}'
            )
            
            flash(f'通知发送成功，共发送给 {affected_count} 个用户', 'success')
            return redirect(url_for('admin.notifications'))
            
        except Exception as e:
            logger.error(f'发送通知失败: {str(e)}')
            db.session.rollback()
            flash('发送失败，请稍后重试', 'danger')
            return redirect(url_for('admin.send_notification'))
    
    users = User.query.all()
    return render_template('admin/notification_form.html', users=users)


@admin.route('/notifications')
@login_required
@admin_required
def notifications():
    notifications_list = Notification.query.order_by(Notification.created_at.desc()).limit(100).all()
    return render_template('admin/notifications.html', notifications=notifications_list)


@admin.route('/api/statistics')
@login_required
@admin_required
def get_statistics():
    start_date_str = request.args.get('start_date')
    end_date_str = request.args.get('end_date')
    
    try:
        now = get_current_utc_time()
        
        if start_date_str:
            start_date = datetime.strptime(start_date_str, '%Y-%m-%d')
        else:
            start_date = now - timedelta(days=7)
        
        if end_date_str:
            end_date = datetime.strptime(end_date_str, '%Y-%m-%d') + timedelta(days=1)
        else:
            end_date = now + timedelta(days=1)
    except ValueError:
        return jsonify({'success': False, 'message': '日期格式错误'})
    
    orders_count = Order.query.filter(
        Order.created_at >= start_date,
        Order.created_at < end_date
    ).count()
    
    total_revenue_result = db.session.query(db.func.sum(Order.paid_amount)).filter(
        Order.created_at >= start_date,
        Order.created_at < end_date,
        Order.status == '已支付'
    ).scalar()
    total_revenue = safe_decimal(total_revenue_result)
    
    reservations_count = Reservation.query.filter(
        Reservation.created_at >= start_date,
        Reservation.created_at < end_date
    ).count()
    
    new_users_count = User.query.filter(
        User.created_at >= start_date,
        User.created_at < end_date
    ).count()
    
    return jsonify({
        'success': True,
        'data': {
            'orders_count': orders_count,
            'total_revenue': float(total_revenue),
            'reservations_count': reservations_count,
            'new_users_count': new_users_count
        }
    })
