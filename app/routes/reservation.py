from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from flask_login import login_required, current_user
from app import db
from app.models import Reservation, ChargingStation, Order, Notification
from datetime import datetime, timedelta
import qrcode
import io
import base64
from config import Config

reservation = Blueprint('reservation', __name__)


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


@reservation.route('/create/<int:station_id>', methods=['GET', 'POST'])
@login_required
def create(station_id):
    station = ChargingStation.query.get_or_404(station_id)
    
    if station.status != '可用':
        flash('该充电桩当前不可用', 'danger')
        return redirect(url_for('charging_station.detail', station_id=station_id))
    
    if request.method == 'POST':
        date_str = request.form.get('date')
        start_hour = request.form.get('start_hour', type=int)
        duration = request.form.get('duration', type=int)
        
        try:
            date = datetime.strptime(date_str, '%Y-%m-%d').date()
        except ValueError:
            flash('请选择有效的日期', 'danger')
            return redirect(url_for('reservation.create', station_id=station_id))
        
        if not start_hour or start_hour < 0 or start_hour > 23:
            flash('请选择有效的开始时间', 'danger')
            return redirect(url_for('reservation.create', station_id=station_id))
        
        if not duration or duration < Config.RESERVATION_MIN_HOURS or duration > Config.RESERVATION_MAX_HOURS:
            flash(f'预约时长必须在{Config.RESERVATION_MIN_HOURS}到{Config.RESERVATION_MAX_HOURS}小时之间', 'danger')
            return redirect(url_for('reservation.create', station_id=station_id))
        
        start_time = datetime.combine(date, datetime.min.time()) + timedelta(hours=start_hour)
        end_time = start_time + timedelta(hours=duration)
        
        if start_time < datetime.now():
            flash('预约时间不能早于当前时间', 'danger')
            return redirect(url_for('reservation.create', station_id=station_id))
        
        if not station.is_available(start_time, end_time):
            flash('该时段已被预约，请选择其他时间', 'danger')
            return redirect(url_for('reservation.create', station_id=station_id))
        
        try:
            reservation_obj = Reservation(
                user_id=current_user.id,
                station_id=station_id,
                start_time=start_time,
                end_time=end_time,
                status='已预约'
            )
            
            db.session.add(reservation_obj)
            db.session.flush()
            
            qr_data = f"reservation:{reservation_obj.id}:{station_id}:{current_user.id}"
            reservation_obj.qr_code = generate_qr_code(qr_data)
            
            order = Order(
                user_id=current_user.id,
                reservation_id=reservation_obj.id,
                station_id=station_id,
                charging_fee=reservation_obj.calculate_charging_fee(),
                overtime_fee=0.0,
                total_amount=reservation_obj.calculate_charging_fee(),
                status='待支付'
            )
            order.generate_order_no()
            
            db.session.add(order)
            db.session.commit()
            
            create_notification(
                current_user.id,
                '预约成功',
                f'您已成功预约充电桩：{station.name}，时间：{start_time.strftime("%Y-%m-%d %H:%M")} - {end_time.strftime("%Y-%m-%d %H:%M")}',
                '预约通知'
            )
            
            flash('预约成功！请尽快完成支付', 'success')
            return redirect(url_for('reservation.detail', reservation_id=reservation_obj.id))
            
        except Exception as e:
            db.session.rollback()
            flash('预约失败，请稍后重试', 'danger')
            return redirect(url_for('reservation.create', station_id=station_id))
    
    today = datetime.now().date()
    min_date = today.strftime('%Y-%m-%d')
    max_date = (today + timedelta(days=7)).strftime('%Y-%m-%d')
    
    return render_template(
        'reservation/create.html',
        station=station,
        min_date=min_date,
        max_date=max_date,
        min_hours=Config.RESERVATION_MIN_HOURS,
        max_hours=Config.RESERVATION_MAX_HOURS
    )


@reservation.route('/<int:reservation_id>')
@login_required
def detail(reservation_id):
    reservation_obj = Reservation.query.get_or_404(reservation_id)
    
    if reservation_obj.user_id != current_user.id and not current_user.is_admin:
        flash('无权访问此预约', 'danger')
        return redirect(url_for('main.index'))
    
    order = Order.query.filter_by(reservation_id=reservation_id).first()
    station = ChargingStation.query.get(reservation_obj.station_id)
    
    return render_template(
        'reservation/detail.html',
        reservation=reservation_obj,
        order=order,
        station=station
    )


@reservation.route('/my')
@login_required
def my_reservations():
    status_filter = request.args.get('status', '')
    
    query = Reservation.query.filter_by(user_id=current_user.id)
    
    if status_filter:
        query = query.filter_by(status=status_filter)
    
    reservations = query.order_by(Reservation.created_at.desc()).all()
    
    return render_template(
        'reservation/my_reservations.html',
        reservations=reservations,
        current_status=status_filter
    )


@reservation.route('/cancel/<int:reservation_id>', methods=['POST'])
@login_required
def cancel(reservation_id):
    reservation_obj = Reservation.query.get_or_404(reservation_id)
    
    if reservation_obj.user_id != current_user.id and not current_user.is_admin:
        flash('无权取消此预约', 'danger')
        return redirect(url_for('main.index'))
    
    if reservation_obj.status not in ['已预约', '待支付']:
        flash('只能取消已预约或待支付的预约', 'danger')
        return redirect(url_for('reservation.detail', reservation_id=reservation_id))
    
    try:
        reservation_obj.status = '已取消'
        
        order = Order.query.filter_by(reservation_id=reservation_id).first()
        if order and order.status == '待支付':
            order.status = '已取消'
        
        db.session.commit()
        
        station = ChargingStation.query.get(reservation_obj.station_id)
        create_notification(
            current_user.id,
            '预约已取消',
            f'您已取消充电桩预约：{station.name}，原预约时间：{reservation_obj.start_time.strftime("%Y-%m-%d %H:%M")}',
            '预约通知'
        )
        
        flash('预约已取消', 'success')
    except Exception as e:
        db.session.rollback()
        flash('取消失败，请稍后重试', 'danger')
    
    return redirect(url_for('reservation.my_reservations'))


@reservation.route('/scan/<int:reservation_id>', methods=['POST'])
@login_required
def scan(reservation_id):
    reservation_obj = Reservation.query.get_or_404(reservation_id)
    
    if reservation_obj.user_id != current_user.id and not current_user.is_admin:
        return jsonify({'success': False, 'message': '无权操作'})
    
    if reservation_obj.status != '已预约':
        return jsonify({'success': False, 'message': '只能对已预约状态进行扫码充电'})
    
    order = Order.query.filter_by(reservation_id=reservation_id).first()
    if order and order.status != '已支付':
        return jsonify({'success': False, 'message': '请先完成支付后再开始充电'})
    
    try:
        reservation_obj.status = '充电中'
        if order:
            order.actual_start_time = datetime.now()
        
        db.session.commit()
        
        station = ChargingStation.query.get(reservation_obj.station_id)
        create_notification(
            current_user.id,
            '开始充电',
            f'您已开始使用充电桩：{station.name}，请按时结束充电',
            '充电通知'
        )
        
        return jsonify({'success': True, 'message': '开始充电成功'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': '操作失败，请稍后重试'})


@reservation.route('/end/<int:reservation_id>', methods=['POST'])
@login_required
def end_charging(reservation_id):
    reservation_obj = Reservation.query.get_or_404(reservation_id)
    
    if reservation_obj.user_id != current_user.id and not current_user.is_admin:
        flash('无权操作此预约', 'danger')
        return redirect(url_for('main.index'))
    
    if reservation_obj.status != '充电中':
        flash('只能对充电中状态进行结束操作', 'danger')
        return redirect(url_for('reservation.detail', reservation_id=reservation_id))
    
    try:
        actual_end_time = datetime.now()
        overtime_fee = reservation_obj.calculate_overtime_fee(actual_end_time)
        
        reservation_obj.status = '已完成'
        
        order = Order.query.filter_by(reservation_id=reservation_id).first()
        if order:
            order.actual_end_time = actual_end_time
            order.overtime_fee = overtime_fee
            order.total_amount = order.charging_fee + overtime_fee
            order.status = '已完成'
        
        db.session.commit()
        
        station = ChargingStation.query.get(reservation_obj.station_id)
        message = f'您已结束使用充电桩：{station.name}'
        if overtime_fee > 0:
            message += f'，超时费用：¥{overtime_fee:.2f}'
        
        create_notification(
            current_user.id,
            '充电结束',
            message,
            '充电通知'
        )
        
        if overtime_fee > 0:
            flash(f'充电结束，超时费用：¥{overtime_fee:.2f}', 'warning')
        else:
            flash('充电已结束', 'success')
        
    except Exception as e:
        db.session.rollback()
        flash('操作失败，请稍后重试', 'danger')
    
    return redirect(url_for('reservation.detail', reservation_id=reservation_id))
