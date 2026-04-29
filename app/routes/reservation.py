from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from flask_login import login_required, current_user
from app import db
from app.models import (
    Reservation, ChargingStation, Order, Notification, 
    FeeCalculationLog, get_current_utc_time
)
from app.utils import generate_qr_code, create_notification, log_operation, sanitize_input
from config import Config
from datetime import datetime, timedelta
from decimal import Decimal
import logging
import json

logger = logging.getLogger(__name__)

reservation = Blueprint('reservation', __name__)


def process_cancellation_with_refund(reservation_obj, user):
    order = Order.query.filter_by(reservation_id=reservation_obj.id).first()
    if not order:
        return False, '无订单记录', Decimal('0.00')
    
    if order.status not in ['已支付', '部分支付', '待支付']:
        return False, '订单不可取消', Decimal('0.00')
    
    refund_amount = Decimal('0.00')
    cancellation_fee = Decimal('0.00')
    reason = '订单未支付'
    
    if order.status in ['已支付', '部分支付']:
        refund_amount, reason = reservation_obj.get_cancellation_refund_amount()
        cancellation_fee = order.get_paid_amount_decimal() - refund_amount
        
        if refund_amount > Decimal('0.00'):
            before_balance = user.get_balance_decimal()
            after_balance = before_balance + refund_amount
            user.set_balance_decimal(after_balance)
            order.set_refund_amount_decimal(refund_amount)
            order.set_cancellation_fee_decimal(cancellation_fee)
            
            details = {
                'paid_amount': str(order.get_paid_amount_decimal()),
                'cancellation_fee': str(cancellation_fee),
                'refund_amount': str(refund_amount),
                'reason': reason
            }
            
            FeeCalculationLog.create_log(
                user_id=user.id,
                fee_type='refund',
                amount=refund_amount,
                before_balance=before_balance,
                after_balance=after_balance,
                reservation_id=reservation_obj.id,
                order_id=order.id,
                description=f'预约取消退款: {reason}',
                details=json.dumps(details, ensure_ascii=False)
            )
            
            if cancellation_fee > Decimal('0.00'):
                FeeCalculationLog.create_log(
                    user_id=user.id,
                    fee_type='cancellation_fee',
                    amount=cancellation_fee,
                    before_balance=before_balance,
                    after_balance=before_balance,
                    reservation_id=reservation_obj.id,
                    order_id=order.id,
                    description=f'预约取消费用: {reason}'
                )
    
    reservation_obj.status = '已取消'
    order.status = '已退款' if refund_amount > Decimal('0.00') else '已取消'
    
    return True, reason, refund_amount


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
                f'您已成功预约充电桩：{station.name}，时间：{start_time.strftime("%Y-%m-%d %H:%M")} - {end_time.strftime("%Y-%m-%d %H:%M")}，预计费用：¥{charging_fee:.2f}，请尽快完成支付。',
                '预约通知',
                commit=False
            )
            
            db.session.commit()
            
            log_operation(
                current_user.id,
                'RESERVATION_CREATE',
                f'创建预约 #{reservation_obj.id}，充电桩：{station.name}，时间：{start_time.strftime("%Y-%m-%d %H:%M")}，预计费用：¥{charging_fee:.2f}'
            )
            
            flash(f'预约成功！预计费用：¥{charging_fee:.2f}，请尽快完成支付', 'success')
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
        max_hours=Config.RESERVATION_MAX_HOURS,
        free_cancel_minutes=Config.CANCELLATION_FREE_MINUTES,
        cancellation_fee_rate=int(Config.CANCELLATION_FEE_RATE * 100)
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
    
    now = get_current_utc_time()
    can_cancel = reservation_obj.status in ['已预约', '待支付']
    can_refund = False
    cancellation_info = None
    
    if reservation_obj.status in ['已预约', '待支付'] and order:
        if order.status in ['已支付', '部分支付']:
            can_refund = True
            time_until_start = reservation_obj.start_time - now
            minutes_until_start = int(time_until_start.total_seconds() / 60)
            
            if minutes_until_start > 0:
                if minutes_until_start >= Config.CANCELLATION_FREE_MINUTES:
                    cancellation_info = f'距离预约开始还有 {minutes_until_start} 分钟，提前 {Config.CANCELLATION_FREE_MINUTES} 分钟以上取消可全额退款'
                else:
                    fee_rate = int(Config.CANCELLATION_FEE_RATE * 100)
                    cancellation_info = f'距离预约开始还有 {minutes_until_start} 分钟，不足 {Config.CANCELLATION_FREE_MINUTES} 分钟取消将收取 {fee_rate}% 取消费'
            else:
                cancellation_info = '预约时间已开始，取消将收取全额费用'
    
    return render_template(
        'reservation/detail.html',
        reservation=reservation_obj,
        order=order,
        station=station,
        can_cancel=can_cancel,
        can_refund=can_refund,
        cancellation_info=cancellation_info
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
        order = Order.query.filter_by(reservation_id=reservation_id).first()
        station = ChargingStation.query.get(reservation_obj.station_id)
        
        success, reason, refund_amount = process_cancellation_with_refund(
            reservation_obj, current_user
        )
        
        if not success:
            flash(reason, 'danger')
            return redirect(url_for('reservation.detail', reservation_id=reservation_id))
        
        message = f'您已取消充电桩预约：{station.name}，原预约时间：{reservation_obj.start_time.strftime("%Y-%m-%d %H:%M")}。{reason}'
        if refund_amount > Decimal('0.00'):
            message += f'，退款金额：¥{refund_amount:.2f}'
        
        create_notification(
            current_user.id,
            '预约已取消',
            message,
            '预约通知',
            commit=False
        )
        
        db.session.commit()
        
        log_operation(
            current_user.id,
            'RESERVATION_CANCEL',
            f'取消预约 #{reservation_id}，充电桩：{station.name}，原因：{reason}，退款：¥{refund_amount:.2f}'
        )
        
        if refund_amount > Decimal('0.00'):
            flash(f'预约已取消，{reason}，退款 ¥{refund_amount:.2f} 已退回账户', 'success')
        else:
            flash(f'预约已取消，{reason}', 'success')
        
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
            f'您已开始使用充电桩：{station.name}，预约结束时间：{reservation_obj.end_time.strftime("%Y-%m-%d %H:%M")}。温馨提示：超时将收取超时费，免费超时时间为 {station.free_overtime_minutes or Config.FREE_OVERTIME_MINUTES} 分钟。',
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


def process_overtime_payment(reservation_obj, order, overtime_fee, actual_end_time):
    from app.models import FeeCalculationLog
    
    user = User.query.get(reservation_obj.user_id)
    if not user:
        logger.error(f'User not found for reservation {reservation_obj.id}')
        return False, '用户不存在'
    
    total_amount = order.get_total_amount_decimal()
    paid_amount = order.get_paid_amount_decimal()
    unpaid_amount = total_amount - paid_amount
    
    if unpaid_amount <= Decimal('0.00'):
        return True, '无未支付费用'
    
    user_balance = user.get_balance_decimal()
    
    if user_balance >= unpaid_amount:
        before_balance = user_balance
        after_balance = user_balance - unpaid_amount
        
        user.set_balance_decimal(after_balance)
        order.set_paid_amount_decimal(total_amount)
        order.status = '已支付'
        
        details = {
            'charging_fee': str(order.get_charging_fee_decimal()),
            'overtime_fee': str(overtime_fee),
            'total_amount': str(total_amount),
            'previously_paid': str(paid_amount),
            'additional_payment': str(unpaid_amount)
        }
        
        FeeCalculationLog.create_log(
            user_id=user.id,
            fee_type='overtime_fee',
            amount=unpaid_amount,
            before_balance=before_balance,
            after_balance=after_balance,
            reservation_id=reservation_obj.id,
            order_id=order.id,
            description=f'超时费用自动扣款，超时时间：{actual_end_time.strftime("%Y-%m-%d %H:%M")}',
            details=json.dumps(details, ensure_ascii=False)
        )
        
        return True, f'超时费用 ¥{unpaid_amount:.2f} 已从账户余额自动扣除'
    else:
        reservation_obj.status = '已超时'
        order.status = '部分支付'
        
        return False, f'余额不足，超时费用 ¥{unpaid_amount:.2f} 未支付。当前余额：¥{user_balance:.2f}'


@reservation.route('/end/<int:reservation_id>', methods=['POST'])
@login_required
def end_charging(reservation_id):
    from app.models import User
    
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
        
        station = ChargingStation.query.get(reservation_obj.station_id)
        
        order = Order.query.filter_by(reservation_id=reservation_id).first()
        overtime_message = ''
        payment_result = None
        payment_success = True
        
        if order:
            order.actual_end_time = actual_end_time
            order.set_overtime_fee_decimal(overtime_fee)
            
            total_amount = order.get_charging_fee_decimal() + overtime_fee
            order.set_total_amount_decimal(total_amount)
            
            if overtime_fee > Decimal('0.00'):
                paid_amount = order.get_paid_amount_decimal()
                
                if current_user.id == reservation_obj.user_id:
                    payment_success, payment_result = process_overtime_payment(
                        reservation_obj, order, overtime_fee, actual_end_time
                    )
                
                if payment_success:
                    reservation_obj.status = '已完成'
                    if payment_result:
                        overtime_message = payment_result
                else:
                    overtime_message = payment_result if payment_result else f'产生超时费用：¥{overtime_fee:.2f}'
            else:
                reservation_obj.status = '已完成'
                order.status = '已完成'
        else:
            reservation_obj.status = '已完成'
        
        message = f'您已结束使用充电桩：{station.name}'
        if overtime_fee > Decimal('0.00'):
            free_minutes = station.free_overtime_minutes or Config.FREE_OVERTIME_MINUTES
            message += f'\n预约结束时间：{reservation_obj.end_time.strftime("%Y-%m-%d %H:%M")}'
            message += f'\n实际结束时间：{actual_end_time.strftime("%Y-%m-%d %H:%M")}'
            message += f'\n免费超时时间：{free_minutes} 分钟'
            message += f'\n超时费用：¥{overtime_fee:.2f}'
            if overtime_message:
                message += f'\n{overtime_message}'
        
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
            f'结束充电，预约 #{reservation_id}，充电桩：{station.name}，超时费用：¥{overtime_fee:.2f}，支付状态：{"成功" if payment_success else "失败"}'
        )
        
        if overtime_fee > Decimal('0.00'):
            if payment_success:
                flash(f'充电结束，超时费用：¥{overtime_fee:.2f}。{overtime_message}', 'success' if payment_success else 'warning')
            else:
                flash(f'充电结束，超时费用：¥{overtime_fee:.2f}。{overtime_message}', 'warning')
        else:
            flash('充电已结束', 'success')
        
    except Exception as e:
        logger.error(f'结束充电失败: {str(e)}')
        db.session.rollback()
        flash('操作失败，请稍后重试', 'danger')
    
    return redirect(url_for('reservation.detail', reservation_id=reservation_id))
