from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from flask_login import login_required, current_user
from functools import wraps
from app import db
from app.models import User, ChargingStation, Reservation, Order, Notification
from datetime import datetime, timedelta
import qrcode
import io
import base64

admin = Blueprint('admin', __name__)


def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            flash('您没有权限访问此页面', 'danger')
            return redirect(url_for('main.index'))
        return f(*args, **kwargs)
    return decorated_function


def generate_qr_code(data):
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


def create_notification(user_id, title, content, notification_type='系统通知'):
    notification = Notification(
        user_id=user_id,
        title=title,
        content=content,
        type=notification_type
    )
    db.session.add(notification)
    db.session.commit()


@admin.route('/')
@login_required
@admin_required
def dashboard():
    total_users = User.query.count()
    total_stations = ChargingStation.query.count()
    available_stations = ChargingStation.query.filter_by(status='可用').count()
    total_reservations = Reservation.query.count()
    today_reservations = Reservation.query.filter(
        Reservation.created_at >= datetime.now().replace(hour=0, minute=0, second=0)
    ).count()
    total_orders = Order.query.count()
    today_orders = Order.query.filter(
        Order.created_at >= datetime.now().replace(hour=0, minute=0, second=0)
    ).count()
    total_revenue = db.session.query(db.func.sum(Order.paid_amount)).filter(
        Order.status == '已支付'
    ).scalar() or 0
    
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
        query = query.filter_by(status=status)
    
    stations_list = query.order_by(ChargingStation.created_at.desc()).all()
    
    return render_template('admin/stations.html', stations=stations_list, current_status=status)


@admin.route('/stations/create', methods=['GET', 'POST'])
@login_required
@admin_required
def create_station():
    if request.method == 'POST':
        name = request.form.get('name')
        location = request.form.get('location')
        latitude = request.form.get('latitude', type=float)
        longitude = request.form.get('longitude', type=float)
        type_station = request.form.get('type', '交流桩')
        power = request.form.get('power', type=float, default=7.0)
        status = request.form.get('status', '可用')
        price_per_hour = request.form.get('price_per_hour', type=float, default=2.0)
        description = request.form.get('description', '')
        
        if not name or not location or latitude is None or longitude is None:
            flash('请填写所有必填项', 'danger')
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
                description=description
            )
            
            qr_data = f"station:{station.id}"
            station.qr_code = generate_qr_code(qr_data)
            
            db.session.add(station)
            db.session.commit()
            
            flash('充电桩创建成功', 'success')
            return redirect(url_for('admin.stations'))
            
        except Exception as e:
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
        name = request.form.get('name')
        location = request.form.get('location')
        latitude = request.form.get('latitude', type=float)
        longitude = request.form.get('longitude', type=float)
        type_station = request.form.get('type', '交流桩')
        power = request.form.get('power', type=float, default=7.0)
        status = request.form.get('status', '可用')
        price_per_hour = request.form.get('price_per_hour', type=float, default=2.0)
        description = request.form.get('description', '')
        
        if not name or not location or latitude is None or longitude is None:
            flash('请填写所有必填项', 'danger')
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
            station.description = description
            
            db.session.commit()
            
            flash('充电桩更新成功', 'success')
            return redirect(url_for('admin.stations'))
            
        except Exception as e:
            db.session.rollback()
            flash('更新失败，请稍后重试', 'danger')
            return redirect(url_for('admin.edit_station', station_id=station_id))
    
    return render_template('admin/station_form.html', station=station)


@admin.route('/stations/<int:station_id>/delete', methods=['POST'])
@login_required
@admin_required
def delete_station(station_id):
    station = ChargingStation.query.get_or_404(station_id)
    
    try:
        db.session.delete(station)
        db.session.commit()
        flash('充电桩删除成功', 'success')
    except Exception as e:
        db.session.rollback()
        flash('删除失败，该充电桩有关联数据', 'danger')
    
    return redirect(url_for('admin.stations'))


@admin.route('/reservations')
@login_required
@admin_required
def reservations():
    status = request.args.get('status', '')
    query = Reservation.query
    
    if status:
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
        query = query.filter_by(status=status)
    
    orders_list = query.order_by(Order.created_at.desc()).all()
    
    return render_template('admin/orders.html', orders=orders_list, current_status=status)


@admin.route('/notifications/create', methods=['GET', 'POST'])
@login_required
@admin_required
def create_notification():
    if request.method == 'POST':
        user_id = request.form.get('user_id', type=int)
        title = request.form.get('title')
        content = request.form.get('content')
        notification_type = request.form.get('type', '系统通知')
        
        if not title or not content:
            flash('请填写标题和内容', 'danger')
            return redirect(url_for('admin.create_notification'))
        
        try:
            if user_id:
                create_notification(user_id, title, content, notification_type)
            else:
                users = User.query.all()
                for user in users:
                    create_notification(user.id, title, content, notification_type)
            
            flash('通知发送成功', 'success')
            return redirect(url_for('admin.dashboard'))
            
        except Exception as e:
            flash('发送失败，请稍后重试', 'danger')
            return redirect(url_for('admin.create_notification'))
    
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
        if start_date_str:
            start_date = datetime.strptime(start_date_str, '%Y-%m-%d')
        else:
            start_date = datetime.now() - timedelta(days=7)
        
        if end_date_str:
            end_date = datetime.strptime(end_date_str, '%Y-%m-%d') + timedelta(days=1)
        else:
            end_date = datetime.now() + timedelta(days=1)
    except ValueError:
        return jsonify({'success': False, 'message': '日期格式错误'})
    
    orders_count = Order.query.filter(
        Order.created_at >= start_date,
        Order.created_at < end_date
    ).count()
    
    total_revenue = db.session.query(db.func.sum(Order.paid_amount)).filter(
        Order.created_at >= start_date,
        Order.created_at < end_date,
        Order.status == '已支付'
    ).scalar() or 0
    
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
            'total_revenue': round(total_revenue, 2),
            'reservations_count': reservations_count,
            'new_users_count': new_users_count
        }
    })
