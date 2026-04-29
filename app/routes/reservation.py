from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from flask_login import login_required, current_user
from app import db
from app.models import Reservation, ChargingStation, Order, Notification, get_current_utc_time
from app.utils import generate_qr_code, create_notification, log_operation, sanitize_input
from config import Config
from datetime import datetime, timedelta
from decimal import Decimal
import logging

logger = logging.getLogger(__name__)

reservation = Blueprint('reservation', __name__)


@reservation.route('/create/<int:station_id>', methods=['GET', 'POST'])
@login_required
def create(station_id):
    station = ChargingStation.query.get_or_404(station_id)
    
    if station.status != '可用':
        flash('该充电桩当前不可用', 'danger')
        return redirect(url_for('charging_station.detail', station_id=station_id))
    
    if request.method == 'POST':
        date_str = request.form.get('date', '')
        start_hour = request.form.get('start_hour', type=int)
        duration = request.form.get('duration', type=int)
        
        if not date_str or not start_hour or not duration:
            flash('请填写所有必填项', 'danger')
            return redirect(url_for('reservation.create', station_id=station_id))
        
        try:
            date = datetime.strptime(date_str, '%Y-%m-%d').date()
        except ValueError:
            flash('请选择有效的日期', 'danger')
            return redirect(url_for('reservation.create', station_id=station_id))
        
        if start_hour is None or start_hour < 0 or start_hour > 23:
            flash('请选择有效的开始时间', 'danger')
            return redirect(url_for('reservation.create', station_id=station_id))
        
        if duration is None or duration < Config.RESERVATION_MIN_HOURS or duration > Config.RESERVATION_MAX_HOURS:
            flash(f'预约时长必须在{Config.RESERVATION_MIN_HOURS}到{Config.RESERVATION_MAX_HOURS}小时之间', 'danger')
            return redirect(url_for('reservation.create', station_id=station_id))
        
        start_time = datetime.combine(date, datetime.min.time()) + timedelta(hours=start_hour)
        end_time = start_time + timedelta(hours=duration)
        
        current_utc = get_current_utc_time()
        if start_time < current_utc:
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
            
            qr_data = f"reservation:{reservation_obj.id}:{station_id}:{current_user.id}:{start_time.strftime('%Y%m%d%H%M')}"
            qr_code = generate_qr_code(qr_data)
            if qr_code:
                reservation_obj.qr_code = qr_code
            
            charging_fee = reservation_obj.calculate_charging_fee()
            
            order = Order(
                user_id=current_user.id,
                reservation_id=reservation_obj.id,
                station_id=station_id
            )
            order.set_charging_fee_decimal(charging_fee)
            order.set_overtime_fee_decimal(Decimal('0.00'))
            order.set_total_amount_decimal(charging_fee)
            order.set_paid_amount_decimal(Decimal('0.00'))
            order.status = '待支付'
            order.generate_order_no()
            
            db.session.add(order)
            
            create_notification(
                current_user.id,
                '预约成功',
                f'您已成功预约充电桩：{station.name}，时间：{start_time.strftime("%Y-%m-%d %H:%M")} - {end_time.strftime("%Y-%m-%d %H:%M")}，请尽快完成支付。',
                '预约通知',
                commit=False
            )
            
            db.session.commit()
            
            log_operation(
                current_user.id,
                'RESERVATION_CREATE',
                f'创建预约 #{reservation_obj.id}，充电桩：{station.name}，时间：{start_time.strftime("%Y-%m-%d %H:%M")}'
            )
            
            flash('预约成功！请尽快完成支付', 'success')
            return redirect(url_for('reservation.detail', reservation_id=reservation_obj.id))
            
        except Exception as e:
            logger.error(f'创建预约失败: {str(e)}')
            db.session.rollback()
            flash('预约失败，请稍后重试', 'danger')
            return redirect(url_for('reservation.create', station_id=station_id))
    
    today = get_current_utc_time().date()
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
        if not Reservation.is_valid_status(None, status_filter):
            flash('无效的预约状态', 'warning')
        else:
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
        if order:
            if order.status == '待支付':
                order.status = '已取消'
            elif order.status == '已支付':
                pass
        
        station = ChargingStation.query.get(reservation_obj.station_id)
        
        create_notification(
            current_user.id,
            '预约已取消',
            f'您已取消充电桩预约：{station.name}，原预约时间：{reservation_obj.start_time.strftime("%Y-%m-%d %H:%M")}',
            '预约通知',
            commit=False
        )
        
        db.session.commit()
        
        log_operation(
            current_user.id,
            'RESERVATION_CANCEL',
            f'取消预约 #{reservation_id}，充电桩：{station.name}'
        )
        
        flash('预约已取消', 'success')
        
    except Exception as e:
        logger.error(f'取消预约失败: {str(e)}')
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
            order.actual_start_time = get_current_utc_time()
        
        station = ChargingStation.query.get(reservation_obj.station_id)
        
        create_notification(
            current_user.id,
            '开始充电',
            f'您已开始使用充电桩：{station.name}，请按时结束充电。预约结束时间：{reservation_obj.end_time.strftime("%Y-%m-%d %H:%M")}',
            '充电通知',
            commit=False
        )
        
        db.session.commit()
        
        log_operation(
            current_user.id,
            'CHARGING_START',
            f'开始充电，预约 #{reservation_id}，充电桩：{station.name}'
        )
        
        return jsonify({'success': True, 'message': '开始充电成功'})
        
    except Exception as e:
        logger.error(f'开始充电失败: {str(e)}')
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
        actual_end_time = get_current_utc_time()
        overtime_fee = reservation_obj.calculate_overtime_fee(actual_end_time)
        
        reservation_obj.status = '已完成'
        
        order = Order.query.filter_by(reservation_id=reservation_id).first()
        if order:
            order.actual_end_time = actual_end_time
            order.set_overtime_fee_decimal(overtime_fee)
            
            total_amount = order.get_charging_fee_decimal() + overtime_fee
            order.set_total_amount_decimal(total_amount)
            
            if overtime_fee > Decimal('0.00'):
                paid_amount = order.get_paid_amount_decimal()
                if paid_amount < total_amount:
                    pass
            
            order.status = '已完成'
        
        station = ChargingStation.query.get(reservation_obj.station_id)
        
        message = f'您已结束使用充电桩：{station.name}'
        if overtime_fee > Decimal('0.00'):
            message += f'，超时费用：¥{overtime_fee:.2f}。请注意：超时费用需另行支付。'
        
        create_notification(
            current_user.id,
            '充电结束',
            message,
            '充电通知',
            commit=False
        )
        
        db.session.commit()
        
        log_operation(
            current_user.id,
            'CHARGING_END',
            f'结束充电，预约 #{reservation_id}，充电桩：{station.name}，超时费用：¥{overtime_fee:.2f}'
        )
        
        if overtime_fee > Decimal('0.00'):
            flash(f'充电结束，超时费用：¥{overtime_fee:.2f}（请联系管理员处理超时费用）', 'warning')
        else:
            flash('充电已结束', 'success')
        
    except Exception as e:
        logger.error(f'结束充电失败: {str(e)}')
        db.session.rollback()
        flash('操作失败，请稍后重试', 'danger')
    
    return redirect(url_for('reservation.detail', reservation_id=reservation_id))
